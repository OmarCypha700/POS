"""The daily summary rule (step 3.5, doc 13 §3, D9). Pure arithmetic on one day's records,
so the server and the device give identical figures: the frontend's
src/domain/summary.js must match it on contracts/test-vectors/daily-summary.json (ADR-043).

Input (decimal strings or Decimals):
    sales:    [{"total", "discount_total" (optional), "tenders": [{"method", "amount", "change"}],
                "lines": [{"quantity", "line_total", "net_total" (optional),
                           "cost_price" (None if unknown)}]}]
    payments: [{"method", "amount"}]   customers paying towards what they owe
    expenses: [{"method", "amount"}]
    reversals: [{"refunds": [{"method", "amount"}],
                 "lines": [{"quantity", "amount", "restock", "cost_price"}]}]   voids and
               returns made that day (step 4.4), whatever day the sale was

Rules:
- Takings per method = amount handed over - change (only cash gives change). Credit is a
  taking but not money in: it is "credit given".
- Money in = takings by cash/MoMo/card/bank + debt payments by the same methods - refunds
  given back by the same methods (step 4.4).
- Cash expected in the drawer = cash in - cash expenses. Opening cash is not included
  (the shift's cash-up has it).
- Discounts = the sales' discount totals. Refunds per method (credit = taken off a debt);
  net sales = sales total - refunds total.
- Gross profit (an estimate: it uses cost prices as they are now) = sum over sale lines
  with a known cost of what the line finally cost (net_total, else line_total) -
  round(quantity x cost), less, for each returned item with a known cost, what it was
  worth - (round(quantity x cost) if it went back on the shelf, else nothing: a write-off
  loses the cost too). Lines without a cost are left out and counted; when there are any,
  the figure is flagged incomplete (`estimate_partial`).
"""

from decimal import Decimal

from apps.sales.calc import round_money

MONEY_METHODS = ("cash", "momo", "card", "bank_transfer")
TENDER_METHODS = (*MONEY_METHODS, "credit")


def _sum_by(rows, methods, currency, *, net_of_change=False):
    totals = dict.fromkeys(methods, Decimal(0))
    for row in rows:
        amount = Decimal(str(row["amount"]))
        if net_of_change:
            amount -= Decimal(str(row.get("change") or 0))
        totals[row["method"]] = totals.get(row["method"], Decimal(0)) + amount
    return {m: round_money(v, currency) for m, v in totals.items()}


def _money(value, currency):
    return str(round_money(value, currency))


def summarise(*, currency, sales, payments, expenses, reversals=()):
    tenders = [t for sale in sales for t in sale["tenders"]]
    takings = _sum_by(tenders, TENDER_METHODS, currency, net_of_change=True)
    collected = _sum_by(payments, MONEY_METHODS, currency)
    spent = _sum_by(expenses, MONEY_METHODS, currency)
    refunded = _sum_by([f for r in reversals for f in r["refunds"]], TENDER_METHODS, currency)
    money_in = {m: takings[m] + collected[m] - refunded[m] for m in MONEY_METHODS}
    sales_total = sum((Decimal(str(s["total"])) for s in sales), Decimal(0))
    refunds_total = sum(refunded.values(), Decimal(0))
    discounts = sum((Decimal(str(s.get("discount_total") or 0)) for s in sales), Decimal(0))

    profit = Decimal(0)
    revenue_counted = Decimal(0)
    lines_without_cost = 0
    for sale in sales:
        for line in sale["lines"]:
            if line.get("cost_price") is None:
                lines_without_cost += 1
                continue
            line_total = Decimal(str(line.get("net_total") or line["line_total"]))
            cost = round_money(
                Decimal(str(line["quantity"])) * Decimal(str(line["cost_price"])), currency
            )
            profit += line_total - cost
            revenue_counted += line_total
    for reversal in reversals:
        for line in reversal["lines"]:
            if line.get("cost_price") is None:
                lines_without_cost += 1
                continue
            amount = Decimal(str(line["amount"]))
            cost = (
                round_money(
                    Decimal(str(line["quantity"])) * Decimal(str(line["cost_price"])), currency
                )
                if line["restock"]
                else Decimal(0)
            )
            profit -= amount - cost
            revenue_counted -= amount

    return {
        "sales": {
            "count": len(sales),
            "total": _money(sales_total, currency),
        },
        "discounts": _money(discounts, currency),
        "refunds": {
            "count": len(reversals),
            "total": _money(refunds_total, currency),
            "by_method": {m: str(v) for m, v in refunded.items()},
        },
        "net_sales": _money(sales_total - refunds_total, currency),
        "takings": {m: str(v) for m, v in takings.items()},
        "credit_given": str(takings["credit"]),
        "debts_collected": {
            "count": len(payments),
            "total": _money(sum(collected.values(), Decimal(0)), currency),
            "by_method": {m: str(v) for m, v in collected.items()},
        },
        "expenses": {
            "count": len(expenses),
            "total": _money(sum(spent.values(), Decimal(0)), currency),
            "by_method": {m: str(v) for m, v in spent.items()},
        },
        "money_in": {
            "total": _money(sum(money_in.values(), Decimal(0)), currency),
            "by_method": {m: str(v) for m, v in money_in.items()},
        },
        "cash_expected": _money(money_in["cash"] - spent["cash"], currency),
        "gross_profit": {
            "amount": _money(profit, currency),
            "revenue_counted": _money(revenue_counted, currency),
            "lines_without_cost": lines_without_cost,
            "estimate_partial": lines_without_cost > 0,
        },
    }
