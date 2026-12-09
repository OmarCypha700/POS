"""Sale totals (Phase 2: cash, no tax or discount). Authoritative on the server; the
frontend's src/domain/sale.js must give identical results for
contracts/test-vectors/sale-totals.json (ADR-043)."""

from dataclasses import dataclass
from decimal import ROUND_FLOOR, ROUND_HALF_UP, Decimal

from apps.platform_core.money import minor_units


def round_money(amount, currency):
    return Decimal(amount).quantize(Decimal(1).scaleb(-minor_units(currency)), ROUND_HALF_UP)


@dataclass(frozen=True)
class Totals:
    line_totals: list
    subtotal: Decimal
    total: Decimal
    change: Decimal


def compute(lines, tendered, currency):
    """`lines` is an iterable of (quantity, unit_price) Decimals."""
    line_totals = [round_money(Decimal(q) * Decimal(p), currency) for q, p in lines]
    subtotal = sum(line_totals, round_money(0, currency))
    total = subtotal
    change = max(round_money(Decimal(tendered) - total, currency), round_money(0, currency))
    return Totals(line_totals=line_totals, subtotal=subtotal, total=total, change=change)


PERCENT = "percent"
AMOUNT = "amount"
HUNDRED = Decimal(100)


class DiscountError(ValueError):
    """A discount the till should never produce: more than what it applies to, or malformed."""

    def __init__(self, message, *, code="invalid_discount", line_no=None):
        super().__init__(message)
        self.code = code
        self.line_no = line_no


@dataclass(frozen=True)
class Priced:
    line_totals: list  # quantity x unit price, rounded (before any discount)
    line_discounts: list  # each line's own discount
    sale_discount_shares: list  # the whole-sale discount spread over the lines
    net_line_totals: list  # what each line finally costs
    subtotal: Decimal  # sum of line_totals
    sale_discount: Decimal  # the whole-sale discount, as money
    discount_total: Decimal  # line discounts + the whole-sale discount
    total: Decimal  # subtotal - discount_total
    max_discount_percent: Decimal  # largest discount on any line, both kinds, as a percentage


def _discount_amount(discount, base, currency, what, line_no=None):
    """Money off `base` for {"type": "percent"|"amount", "value": "…"}; never more than base."""
    if not discount:
        return round_money(0, currency)
    kind, value = discount.get("type"), Decimal(str(discount.get("value")))
    if kind == PERCENT:
        if not Decimal(0) <= value <= HUNDRED:
            raise DiscountError(f"{what}: a percentage must be 0 to 100.", line_no=line_no)
        amount = round_money(base * value / HUNDRED, currency)
    elif kind == AMOUNT:
        amount = round_money(value, currency)
        if amount < 0:
            raise DiscountError(f"{what}: the discount cannot be negative.", line_no=line_no)
    else:
        raise DiscountError(f"{what}: unknown discount type {kind!r}.", line_no=line_no)
    if amount > base:
        raise DiscountError(
            f"{what}: the discount is more than the price.",
            code="discount_too_large",
            line_no=line_no,
        )
    return amount


def _spread(amount, weights, currency):
    """Split `amount` over lines in proportion to `weights`, to the minor unit (largest
    remainder: round each share down, then give the leftover units, one each, to the lines
    with the largest remainders, earlier lines first on ties). Shares add up exactly."""
    unit = Decimal(1).scaleb(-minor_units(currency))
    zero = round_money(0, currency)
    total = sum(weights, zero)
    if amount == 0 or total == 0:
        return [zero for _ in weights]
    exact = [amount * w / total for w in weights]
    shares = [(e / unit).to_integral_value(rounding=ROUND_FLOOR) * unit for e in exact]
    left = int((amount - sum(shares, zero)) / unit)
    order = sorted(range(len(weights)), key=lambda i: (-(exact[i] - shares[i]), i))
    for i in order[:left]:
        shares[i] += unit
    return [round_money(s, currency) for s in shares]


def price_sale(lines, currency, sale_discount=None):
    """Totals with discounts (step 4.3). `lines` is a list of dicts with quantity, unit_price
    and an optional discount; `sale_discount` is optional. Must match frontend
    src/domain/sale.js `priceSale` for contracts/test-vectors/discounts.json (ADR-043).

    Line discounts come off each line first; a whole-sale discount then comes off what is
    left and is spread over the lines in proportion, so every line knows what it finally cost
    (needed for returns, step 4.4, and reports by product)."""
    zero = round_money(0, currency)
    gross, own = [], []
    for number, line in enumerate(lines, start=1):
        amount = round_money(Decimal(line["quantity"]) * Decimal(line["unit_price"]), currency)
        gross.append(amount)
        own.append(
            _discount_amount(line.get("discount"), amount, currency, f"Line {number}", number)
        )
    after_lines = [g - d for g, d in zip(gross, own, strict=True)]
    remaining = sum(after_lines, zero)
    whole = _discount_amount(sale_discount, remaining, currency, "Sale discount")
    shares = _spread(whole, after_lines, currency)
    net = [a - s for a, s in zip(after_lines, shares, strict=True)]
    subtotal = sum(gross, zero)
    discount_total = sum(own, zero) + whole
    rates = [
        ((d + s) * HUNDRED / g).quantize(Decimal("0.01"), ROUND_HALF_UP)
        for g, d, s in zip(gross, own, shares, strict=True)
        if g > 0
    ]
    return Priced(
        line_totals=gross,
        line_discounts=own,
        sale_discount_shares=shares,
        net_line_totals=net,
        subtotal=subtotal,
        sale_discount=whole,
        discount_total=discount_total,
        total=subtotal - discount_total,
        max_discount_percent=max(rates, default=Decimal("0.00")),
    )


CASH = "cash"
NON_CASH_METHODS = ("momo", "card", "bank_transfer")  # recorded, not verified (step 3.1)
CREDIT = "credit"  # owed by the customer (step 3.3); like the others, gives no change


@dataclass(frozen=True)
class Payment:
    tendered: Decimal
    cash: Decimal
    non_cash: Decimal
    change: Decimal
    tender_changes: list
    paid_in_full: bool
    non_cash_over_total: bool


def allocate_tenders(total, tenders, currency):
    """Split a payment across methods (doc 13 §4.3). `tenders` is a list of (method, amount).

    Only cash can give change: change = min(max(tendered - total, 0), cash), handed back from
    the cash tenders in the order given. Must match frontend src/domain/sale.js
    `allocateTenders` for the `tender_cases` in contracts/test-vectors/sale-totals.json."""
    zero = round_money(0, currency)
    total = round_money(total, currency)
    amounts = [(method, round_money(amount, currency)) for method, amount in tenders]
    tendered = sum((a for _, a in amounts), zero)
    cash = sum((a for m, a in amounts if m == CASH), zero)
    non_cash = tendered - cash
    change = min(max(tendered - total, zero), cash)
    remaining = change
    tender_changes = []
    for method, amount in amounts:
        given = min(remaining, amount) if method == CASH else zero
        remaining -= given
        tender_changes.append(given)
    return Payment(
        tendered=tendered,
        cash=cash,
        non_cash=non_cash,
        change=change,
        tender_changes=tender_changes,
        paid_in_full=tendered >= total,
        non_cash_over_total=non_cash > total,
    )


# ---------------------------------------------------------------- voids and returns (4.4)

TENDER_METHODS = (CASH, *NON_CASH_METHODS, CREDIT)


class ReturnError(ValueError):
    """A return the till should never produce: an unknown line, nothing returned, or more
    than the line sold in one go."""

    def __init__(self, message, *, code="invalid_return"):
        super().__init__(message)
        self.code = code


@dataclass(frozen=True)
class ReturnPriced:
    line_amounts: list  # what each returned item is worth, in the order given
    refund_total: Decimal


def return_amounts(lines, already, items, currency):
    """What returned items are worth (step 4.4). Must match frontend src/domain/reversal.js
    for contracts/test-vectors/reversals.json (ADR-043).

    `lines`: the sale's lines, [{"quantity", "net_total"}] (net_total is after discounts).
    `already`: quantity already returned per line, same order. `items`: [{"line": index,
    "quantity"}]. Each item is worth round(net x (already + q) / sold) - round(net x already
    / sold): returning a line bit by bit always adds up to exactly what it cost."""
    zero = round_money(0, currency)
    amounts, seen = [], set()
    for item in items:
        index = item["line"]
        if not 0 <= index < len(lines) or index in seen:
            raise ReturnError("A returned item names an unknown line, or the same line twice.")
        seen.add(index)
        sold = Decimal(str(lines[index]["quantity"]))
        net = Decimal(str(lines[index]["net_total"]))
        before = Decimal(str(already[index] or 0))
        quantity = Decimal(str(item["quantity"]))
        if quantity <= 0 or quantity > sold:
            raise ReturnError(f"Line {index + 1}: a return must be more than 0 and at most {sold}.")
        amounts.append(
            round_money(net * (before + quantity) / sold, currency)
            - round_money(net * before / sold, currency)
        )
    return ReturnPriced(line_amounts=amounts, refund_total=sum(amounts, zero))


def paid_by_method(tenders, currency):
    """What a sale took per method, net of change: {"cash": …, "momo": …, …, "credit": …}."""
    paid = dict.fromkeys(TENDER_METHODS, round_money(0, currency))
    for t in tenders:
        amount = Decimal(str(t["amount"])) - Decimal(str(t.get("change") or 0))
        paid[t["method"]] = round_money(paid[t["method"]] + amount, currency)
    return paid


def refund_check(paid, refunded_before, refunds, currency):
    """Refunds against what was paid (step 4.4, D6). Refunds go back the way the customer
    paid, or in cash: MoMo, card, bank and credit refunds are each limited to what was paid
    that way; cash only by the total. Returns {"remaining": per method before these refunds,
    with "total", "over": methods (and "total") these refunds take past what was paid}."""
    zero = round_money(0, currency)

    def amount(value):
        return round_money(Decimal(str(value or 0)), currency)

    now = dict.fromkeys(TENDER_METHODS, zero)
    for r in refunds:
        now[r["method"]] += amount(r["amount"])
    before = {m: amount(refunded_before.get(m)) for m in TENDER_METHODS}
    remaining = {m: amount(paid.get(m)) - before[m] for m in TENDER_METHODS}
    over = [m for m in TENDER_METHODS if m != CASH and now[m] > remaining[m]]
    paid_total = sum((amount(paid.get(m)) for m in TENDER_METHODS), zero)
    remaining_total = paid_total - sum(before.values(), zero)
    if sum(now.values(), zero) > remaining_total:
        over.append("total")
    return {
        "remaining": {**{m: str(v) for m, v in remaining.items()}, "total": str(remaining_total)},
        "over": over,
    }
