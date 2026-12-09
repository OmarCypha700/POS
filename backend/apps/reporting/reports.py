"""Core reports (step 4.9, doc 16 §3). Each report is a table: columns, rows and, where adding
up makes sense, a totals row that is the sum of the rows. The screen and the CSV are built
from the same table, so they always match.

Rules shared with the daily summary (reporting.calc), so the figures agree:
- Records are placed by the time the device recorded them, in the business's timezone.
- A void or return counts on the day it was made, whatever day the sale was.
- Takings are net of change; credit is a taking but not money in.
- Profit is an estimate from CURRENT cost prices; products without a cost are left out.
"""

from collections import defaultdict
from decimal import Decimal
from zoneinfo import ZoneInfo

from apps.accounts import selectors as accounts
from apps.cash_management import selectors as shifts
from apps.customers import selectors as customers
from apps.inventory import selectors as inventory
from apps.sales import selectors as sales
from apps.sales.calc import round_money

ZERO = Decimal(0)
MONEY_METHODS = ("cash", "momo", "card", "bank_transfer")
METHOD_LABELS = {
    "cash": "Cash",
    "momo": "Mobile money",
    "card": "Card",
    "bank_transfer": "Bank transfer",
    "credit": "On credit",
}
MOVEMENT_REASONS = {
    "opening": "Opening stock",
    "sale": "Sale",
    "adjustment": "Recount",
    "return": "Customer return",
    "write_off": "Returned, written off",
    "damaged": "Damaged",
    "expired": "Expired",
    "theft": "Theft or loss",
    "found": "Found",
    "correction": "Correction",
    "transfer_out": "Sent to another branch",
    "transfer_in": "Received from another branch",
    "stocktake": "Stocktake",
    "receipt": "Received from a supplier",
}


def col(key, label, kind="text"):
    """kind: text, money, quantity, count or datetime (business time, YYYY-MM-DD HH:MM)."""
    return {"key": key, "label": label, "kind": kind}


class Context:
    """What a report needs: the period, the branches, the currency and timezone, and
    whether the viewer may see costs."""

    def __init__(self, *, start, end, days, branch_ids, branch_id, currency, tz, show_cost):
        self.start, self.end, self.days = start, end, days
        self.scope = {"branch_ids": branch_ids, "branch_id": branch_id}
        self.currency = currency
        self.zone = ZoneInfo(tz)
        self.show_cost = show_cost

    def money(self, value):
        return None if value is None else str(round_money(value, self.currency))

    def when(self, value):
        return value.astimezone(self.zone).strftime("%Y-%m-%d %H:%M") if value else None

    def day(self, value):
        return value.astimezone(self.zone).date()

    def sales(self):
        return sales.sales_for_report(start=self.start, end=self.end, **self.scope)

    def reversals(self):
        return sales.reversals_for_report(start=self.start, end=self.end, **self.scope)


def qty(value):
    value = Decimal(value)
    return f"{value.normalize():f}" if value else "0"


def _line_cost(quantity, cost_price, currency):
    return round_money(Decimal(quantity) * Decimal(cost_price), currency)


# ---------------------------------------------------------------- sales grouped by something

PRODUCT_FIGURES = [
    col("sold", "Sold", "quantity"),
    col("gross", "Sales before discounts", "money"),
    col("discounts", "Discounts", "money"),
    col("sales", "Sales", "money"),
    col("returned", "Returned", "quantity"),
    col("refunds", "Refunds", "money"),
    col("net", "Net sales", "money"),
]
PROFIT = col("profit", "Estimated profit", "money")


def _group_lines(ctx, key_of, label_of):
    """Sales and returns per group (a size, or a category), with estimated profit."""
    groups = {}

    def group(line):
        key = key_of(line)
        if key not in groups:
            groups[key] = {
                **label_of(line),
                "sold": ZERO,
                "gross": ZERO,
                "sales": ZERO,
                "returned": ZERO,
                "refunds": ZERO,
                "profit": ZERO,
                "no_cost": False,
            }
        return groups[key]

    for sale in ctx.sales():
        for line in sale["lines"]:
            g = group(line)
            g["sold"] += line["quantity"]
            g["gross"] += line["line_total"]
            g["sales"] += line["net_total"]
            if line["cost_price"] is None:
                g["no_cost"] = True
            else:
                g["profit"] += line["net_total"] - _line_cost(
                    line["quantity"], line["cost_price"], ctx.currency
                )
    for reversal in ctx.reversals():
        for line in reversal["lines"]:
            g = group(line)
            g["returned"] += line["quantity"]
            g["refunds"] += line["amount"]
            if line["cost_price"] is None:
                g["no_cost"] = True
            else:
                back = (
                    _line_cost(line["quantity"], line["cost_price"], ctx.currency)
                    if line["restock"]
                    else ZERO
                )
                g["profit"] -= line["amount"] - back
    return groups


def _figure_rows(ctx, groups, text_keys):
    rows = []
    without_cost = 0
    for g in groups:
        row = {k: g[k] for k in text_keys}
        row.update(
            sold=qty(g["sold"]),
            gross=ctx.money(g["gross"]),
            discounts=ctx.money(g["gross"] - g["sales"]),
            sales=ctx.money(g["sales"]),
            returned=qty(g["returned"]),
            refunds=ctx.money(g["refunds"]),
            net=ctx.money(g["sales"] - g["refunds"]),
        )
        if ctx.show_cost:
            row["profit"] = None if g["no_cost"] else ctx.money(g["profit"])
            without_cost += g["no_cost"]
        rows.append(row)
    notes = []
    if ctx.show_cost and without_cost:
        notes.append(
            f"{without_cost} row(s) have no cost price, so their profit is left out of the total."
        )
    if ctx.show_cost:
        notes.append("Profit is an estimate from today's cost prices.")
    return rows, notes


def sales_by_product(ctx):
    groups = _group_lines(
        ctx,
        lambda line: line["variant_id"],
        lambda line: {
            "product": line["product"],
            "size": line["size"],
            "category": line["category"] or "No category",
        },
    )
    ordered = sorted(groups.values(), key=lambda g: (g["product"].lower(), g["size"].lower()))
    rows, notes = _figure_rows(ctx, ordered, ["product", "size", "category"])
    columns = [col("product", "Product"), col("size", "Size"), col("category", "Category")]
    return _table(ctx, columns + PRODUCT_FIGURES + ([PROFIT] if ctx.show_cost else []), rows, notes)


def sales_by_category(ctx):
    groups = _group_lines(
        ctx,
        lambda line: line["category_id"],
        lambda line: {"category": line["category"] or "No category"},
    )
    ordered = sorted(groups.values(), key=lambda g: g["category"].lower())
    rows, notes = _figure_rows(ctx, ordered, ["category"])
    columns = [col("category", "Category")]
    return _table(ctx, columns + PRODUCT_FIGURES + ([PROFIT] if ctx.show_cost else []), rows, notes)


SALE_FIGURES = [
    col("sales_count", "Sales", "count"),
    col("gross", "Sales before discounts", "money"),
    col("discounts", "Discounts", "money"),
    col("sales", "Sales", "money"),
    col("voids", "Voids", "count"),
    col("returns", "Returns", "count"),
    col("refunds", "Refunds", "money"),
    col("net", "Net sales", "money"),
]


def _by_record(ctx, key_of, label_of):
    groups = {}

    def group(record):
        key = key_of(record)
        if key not in groups:
            groups[key] = {
                "label": label_of(record),
                "sales_count": 0,
                "gross": ZERO,
                "sales": ZERO,
                "voids": 0,
                "returns": 0,
                "refunds": ZERO,
            }
        return groups[key]

    for sale in ctx.sales():
        g = group(sale)
        g["sales_count"] += 1
        g["gross"] += sale["subtotal"]
        g["sales"] += sale["total"]
    for reversal in ctx.reversals():
        g = group(reversal)
        g["voids" if reversal["kind"] == "void" else "returns"] += 1
        g["refunds"] += reversal["refund_total"]
    return groups


def _sale_rows(ctx, groups):
    return [
        {
            **g["label"],
            "sales_count": g["sales_count"],
            "gross": ctx.money(g["gross"]),
            "discounts": ctx.money(g["gross"] - g["sales"]),
            "sales": ctx.money(g["sales"]),
            "voids": g["voids"],
            "returns": g["returns"],
            "refunds": ctx.money(g["refunds"]),
            "net": ctx.money(g["sales"] - g["refunds"]),
        }
        for g in groups
    ]


def sales_by_staff(ctx):
    groups = _by_record(ctx, lambda r: r["membership_id"], lambda r: r["membership_id"])
    names = accounts.member_names(groups.keys())
    for g in groups.values():
        g["label"] = {"staff": names.get(g["label"], "Not recorded")}
    ordered = sorted(groups.values(), key=lambda g: g["label"]["staff"].lower())
    notes = [
        "Sales count for the person who sold; voids, returns and refunds for the person "
        "who gave them."
    ]
    columns = [col("staff", "Staff member"), *SALE_FIGURES]
    return _table(ctx, columns, _sale_rows(ctx, ordered), notes)


def sales_by_till(ctx):
    groups = _by_record(
        ctx,
        lambda r: r["register_id"],
        lambda r: {"till": r["register_name"], "branch": r["branch_name"]},
    )
    ordered = sorted(
        groups.values(), key=lambda g: (g["label"]["branch"].lower(), g["label"]["till"].lower())
    )
    columns = [col("till", "Till"), col("branch", "Branch"), *SALE_FIGURES]
    return _table(ctx, columns, _sale_rows(ctx, ordered), [])


def sales_by_day(ctx):
    groups = _by_record(ctx, lambda r: ctx.day(r["at"]), lambda r: None)
    rows = []
    for day in ctx.days:  # every day of the period, also days without sales
        g = groups.get(day) or {
            "sales_count": 0,
            "gross": ZERO,
            "sales": ZERO,
            "voids": 0,
            "returns": 0,
            "refunds": ZERO,
        }
        g["label"] = {"date": day.isoformat()}
        rows.append(g)
    return _table(ctx, [col("date", "Date"), *SALE_FIGURES], _sale_rows(ctx, rows), [])


# ---------------------------------------------------------------- payments


def payment_methods(ctx):
    takings = defaultdict(lambda: ZERO)
    for sale in ctx.sales():
        for t in sale["tenders"]:
            takings[t["method"]] += Decimal(t["amount"]) - Decimal(t["change"] or 0)
    debts = defaultdict(lambda: ZERO)
    for p in customers.payments_for_summary(
        start=ctx.start,
        end=ctx.end,
        branch_ids=ctx.scope["branch_ids"],
        branch_id=ctx.scope["branch_id"],
    ):
        debts[p["method"]] += Decimal(p["amount"])
    refunds = defaultdict(lambda: ZERO)
    for reversal in ctx.reversals():
        for f in reversal["refunds"]:
            refunds[f["method"]] += Decimal(f["amount"])
    rows = []
    for method, label in METHOD_LABELS.items():
        money = method in MONEY_METHODS
        rows.append(
            {
                "method": label,
                "takings": ctx.money(takings[method]),
                "debts": ctx.money(debts[method]) if money else None,
                "refunds": ctx.money(refunds[method]),
                "money_in": (
                    ctx.money(takings[method] + debts[method] - refunds[method]) if money else None
                ),
            }
        )
    columns = [
        col("method", "Method"),
        col("takings", "Taken at the till", "money"),
        col("debts", "Debts paid", "money"),
        col("refunds", "Refunded", "money"),
        col("money_in", "Money in", "money"),
    ]
    notes = [
        "Taken at the till is after change. On credit is what customers took on account; "
        "its refunds were taken off what they owe.",
        "Mobile money, card and bank amounts are as recorded at the till, not checked "
        "with the provider.",
    ]
    return _table(ctx, columns, rows, notes)


# ---------------------------------------------------------------- lists of records


def discounts(ctx):
    found = [s for s in ctx.sales() if s["discount_total"]]
    names = accounts.member_names(s["membership_id"] for s in found)
    rows = [
        {
            "at": ctx.when(s["at"]),
            "receipt": s["receipt_no"],
            "branch": s["branch_name"],
            "till": s["register_name"],
            "staff": names.get(s["membership_id"], "Not recorded"),
            "gross": ctx.money(s["subtotal"]),
            "discount": ctx.money(s["discount_total"]),
            "sales": ctx.money(s["total"]),
            "approved": "Yes" if s["approved"] else "No",
        }
        for s in found
    ]
    columns = [
        col("at", "Date", "datetime"),
        col("receipt", "Receipt"),
        col("branch", "Branch"),
        col("till", "Till"),
        col("staff", "Staff member"),
        col("gross", "Before discount", "money"),
        col("discount", "Discount", "money"),
        col("sales", "Paid", "money"),
        col("approved", "Manager approved"),
    ]
    return _table(ctx, columns, rows, ["Only sales with a discount are listed."])


def voids_and_returns(ctx):
    found = ctx.reversals()
    names = accounts.member_names(r["membership_id"] for r in found)
    rows = []
    for r in found:
        by_method = defaultdict(lambda: ZERO)
        for f in r["refunds"]:
            by_method[f["method"]] += Decimal(f["amount"])
        rows.append(
            {
                "at": ctx.when(r["at"]),
                "receipt": r["receipt_no"],
                "sale_receipt": r["sale_receipt_no"],
                "kind": "Void" if r["kind"] == "void" else "Return",
                "branch": r["branch_name"],
                "till": r["register_name"],
                "staff": names.get(r["membership_id"], "Not recorded"),
                "refunds": ctx.money(r["refund_total"]),
                "how": "; ".join(
                    f"{METHOD_LABELS.get(m, m)} {ctx.money(a)}" for m, a in by_method.items()
                ),
                "reason": r["reason"],
                "approved": "Yes" if r["approved"] else "No",
            }
        )
    columns = [
        col("at", "Date", "datetime"),
        col("receipt", "Refund receipt"),
        col("sale_receipt", "Sale receipt"),
        col("kind", "Void or return"),
        col("branch", "Branch"),
        col("till", "Till"),
        col("staff", "Given by"),
        col("refunds", "Value", "money"),
        col("how", "Refunded as"),
        col("reason", "Reason"),
        col("approved", "Manager approved"),
    ]
    return _table(ctx, columns, rows, [])


def shift_report(ctx):
    found = shifts.shifts_for_report(start=ctx.start, end=ctx.end, **ctx.scope)
    names = accounts.member_names([s["opened_by"] for s in found] + [s["closed_by"] for s in found])
    rows = [
        {
            "till": s["register_name"],
            "branch": s["branch_name"],
            "opened": ctx.when(s["opened_at"]),
            "opened_by": names.get(s["opened_by"], ""),
            "closed": ctx.when(s["closed_at"]),
            "closed_by": names.get(s["closed_by"], ""),
            "float": ctx.money(s["opening_float"]),
            "expected": ctx.money(s["expected_cash"]),
            "counted": ctx.money(s["counted_cash"]),
            "difference": ctx.money(s["difference"]),
            "status": "Open" if s["status"] == "open" else "Closed",
            "note": s["close_note"],
        }
        for s in found
    ]
    columns = [
        col("till", "Till"),
        col("branch", "Branch"),
        col("opened", "Opened", "datetime"),
        col("opened_by", "Opened by"),
        col("closed", "Closed", "datetime"),
        col("closed_by", "Closed by"),
        col("float", "Opening cash", "money"),
        col("expected", "Expected", "money"),
        col("counted", "Counted", "money"),
        col("difference", "Over (+) or short (−)", "money"),
        col("status", "Status"),
        col("note", "Note"),
    ]
    notes = ["Shifts opened in the period. Expected cash includes the opening cash."]
    return _table(ctx, columns, rows, notes)


# ---------------------------------------------------------------- stock


def stock_on_hand(ctx):
    found = inventory.stock_levels_for_report(**ctx.scope)
    rows = []
    without_cost = 0
    for lv in found:
        row = {
            "product": lv["product"],
            "size": lv["size"],
            "category": lv["category"] or "No category",
            "branch": lv["branch_name"],
            "on_sale": "Yes" if lv["is_active"] else "No",
            "on_hand": qty(lv["on_hand"]),
        }
        if ctx.show_cost:
            cost = lv["cost_price"]
            without_cost += cost is None
            row["cost"] = ctx.money(cost)
            row["value"] = None if cost is None else ctx.money(Decimal(lv["on_hand"]) * cost)
        rows.append(row)
    columns = [
        col("product", "Product"),
        col("size", "Size"),
        col("category", "Category"),
        col("branch", "Branch"),
        col("on_sale", "For sale"),
        col("on_hand", "On hand", "quantity"),
    ]
    notes = ["Stock as it is now; the dates do not apply."]
    if ctx.show_cost:
        columns += [col("cost", "Cost price", "money"), col("value", "Value at cost", "money")]
        notes.append("Value at cost uses today's cost prices; stock below zero lowers the value.")
        if without_cost:
            notes.append(f"{without_cost} row(s) have no cost price and no value.")
    return _table(ctx, columns, rows, notes, totals_of=["value"] if ctx.show_cost else [])


def stock_movements(ctx):
    found = inventory.movements_for_report(start=ctx.start, end=ctx.end, **ctx.scope)
    names = accounts.member_names(m["membership_id"] for m in found)
    rows = [
        {
            "at": ctx.when(m["at"]),
            "product": m["product"],
            "size": m["size"],
            "branch": m["branch_name"],
            "reason": MOVEMENT_REASONS.get(m["reason"], m["reason"]),
            "change": qty(m["qty_delta"]),
            "balance": qty(m["balance_after"]),
            "staff": names.get(m["membership_id"], ""),
            "note": m["note"],
        }
        for m in found
    ]
    columns = [
        col("at", "Date", "datetime"),
        col("product", "Product"),
        col("size", "Size"),
        col("branch", "Branch"),
        col("reason", "Why"),
        col("change", "Change", "quantity"),
        col("balance", "Stock after", "quantity"),
        col("staff", "By"),
        col("note", "Note"),
    ]
    return _table(ctx, columns, rows, [], totals_of=[])


# ---------------------------------------------------------------- the table


def _table(ctx, columns, rows, notes, totals_of=None):
    """Totals: the sum of each money, count and quantity column (or only `totals_of`).
    Nothing to add up (e.g. no money columns) gives no totals row."""
    keys = (
        [c["key"] for c in columns if c["kind"] in ("money", "count", "quantity")]
        if totals_of is None
        else totals_of
    )
    kinds = {c["key"]: c["kind"] for c in columns}
    totals = None
    if keys:
        totals = {}
        for key in keys:
            values = [r[key] for r in rows if r.get(key) not in (None, "")]
            if kinds[key] == "count":
                totals[key] = sum(values)
            elif kinds[key] == "quantity":
                totals[key] = qty(sum((Decimal(v) for v in values), ZERO))
            else:
                totals[key] = ctx.money(sum((Decimal(v) for v in values), ZERO))
    return {"columns": columns, "rows": rows, "totals": totals, "notes": notes}


SALES_REPORTS = {
    "by-product": ("Sales by product", sales_by_product),
    "by-category": ("Sales by category", sales_by_category),
    "by-staff": ("Sales by staff member", sales_by_staff),
    "by-till": ("Sales by till", sales_by_till),
    "by-day": ("Sales by day", sales_by_day),
    "payment-methods": ("Payment methods", payment_methods),
    "discounts": ("Discounts", discounts),
    "voids-and-returns": ("Voids and returns", voids_and_returns),
    "shifts": ("Shifts", shift_report),
}
STOCK_REPORTS = {
    "on-hand": ("Stock on hand", stock_on_hand),
    "movements": ("Stock movements", stock_movements),
}
