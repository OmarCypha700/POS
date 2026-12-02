"""Sale totals (Phase 2: cash, no tax or discount). Authoritative on the server; the
frontend's src/domain/sale.js must give identical results for
contracts/test-vectors/sale-totals.json (ADR-043)."""

from dataclasses import dataclass
from decimal import ROUND_HALF_UP, Decimal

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
