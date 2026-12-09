"""The cash-expected rule for a shift (step 4.1, doc 16 §4.3). Pure arithmetic, so the till
and the server give identical figures: the frontend's src/domain/shift.js must match it on
contracts/test-vectors/shift-cash.json (ADR-043).

Input (decimal strings or Decimals):
    opening_float
    sales:     [{"tenders": [{"method", "amount", "change"}]}]
    payments:  [{"method", "amount"}]   debt payments taken at this till
    expenses:  [{"method", "amount"}]   paid from this till
    movements: [{"kind": "pay_in" | "payout" | "drop", "amount"}]
    refunds:   [{"method", "amount"}]   refunds given at this till (voids, returns: 4.4)

expected = float + cash sales (cash handed over - change) + cash debt payments + pay-ins
           - payouts - drops - cash refunds - cash expenses
Only cash counts: MoMo, card, bank and credit never enter the drawer.
"""

from decimal import Decimal

from apps.sales.calc import round_money

KINDS = ("pay_in", "payout", "drop")


def _d(value):
    return Decimal(str(value))


def expected_cash(*, currency, opening_float, sales, payments, expenses, movements, refunds=()):
    cash_sales = sum(
        (
            _d(t["amount"]) - _d(t.get("change") or 0)
            for sale in sales
            for t in sale["tenders"]
            if t["method"] == "cash"
        ),
        Decimal(0),
    )
    cash_payments = sum((_d(p["amount"]) for p in payments if p["method"] == "cash"), Decimal(0))
    cash_expenses = sum((_d(e["amount"]) for e in expenses if e["method"] == "cash"), Decimal(0))
    cash_refunds = sum((_d(r["amount"]) for r in refunds if r["method"] == "cash"), Decimal(0))
    by_kind = dict.fromkeys(KINDS, Decimal(0))
    for m in movements:
        if m["kind"] not in by_kind:
            raise ValueError(f"unknown cash movement kind {m['kind']!r}")
        by_kind[m["kind"]] += _d(m["amount"])

    expected = (
        _d(opening_float)
        + cash_sales
        + cash_payments
        + by_kind["pay_in"]
        - by_kind["payout"]
        - by_kind["drop"]
        - cash_refunds
        - cash_expenses
    )

    def money(value):
        return str(round_money(value, currency))

    return {
        "opening_float": money(_d(opening_float)),
        "cash_sales": money(cash_sales),
        "cash_debt_payments": money(cash_payments),
        "pay_ins": money(by_kind["pay_in"]),
        "payouts": money(by_kind["payout"]),
        "drops": money(by_kind["drop"]),
        "cash_refunds": money(cash_refunds),
        "cash_expenses": money(cash_expenses),
        "sales_count": len(sales),
        "expected": money(expected),
    }


def difference(*, currency, counted, expected):
    """counted - expected: positive is over, negative is short."""
    return str(round_money(_d(counted) - _d(expected), currency))
