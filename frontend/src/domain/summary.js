import Big from "big.js";

import { formatAmount, roundMoney } from "./money";
import { PAYMENT_METHODS, TENDER_METHODS } from "./sale";

/**
 * The daily summary rule (step 3.5). Must give the same result as
 * backend/apps/reporting/calc.py for contracts/test-vectors/daily-summary.json (ADR-043).
 *
 * - Takings per method = amount handed over - change (only cash gives change). Credit is a
 *   taking but not money in: it is "credit given".
 * - Money in = takings by cash/MoMo/card/bank + debt payments by the same methods.
 * - Cash expected in the drawer = cash in - cash expenses (opening cash not included).
 * - Gross profit (an estimate from cost prices as they are now) = sum over lines with a
 *   known cost of line_total - round(quantity x cost). Lines without a cost are counted;
 *   when there are any the estimate is partial.
 *
 * @param {{ currency: string,
 *   sales: {total: string, tenders: {method: string, amount: string, change?: string}[],
 *           lines: {quantity: string, line_total: string, cost_price: string|null}[]}[],
 *   payments: {method: string, amount: string}[],
 *   expenses: {method: string, amount: string}[] }} day
 */
export function summariseDay({ currency, sales, payments, expenses }) {
  const money = (value) => formatAmount(value, currency);
  const sumBy = (rows, methods, netOfChange = false) => {
    const totals = Object.fromEntries(methods.map((m) => [m, new Big(0)]));
    for (const row of rows) {
      let amount = new Big(row.amount);
      if (netOfChange) amount = amount.minus(row.change || 0);
      totals[row.method] = (totals[row.method] ?? new Big(0)).plus(amount);
    }
    return Object.fromEntries(Object.entries(totals).map(([m, v]) => [m, roundMoney(v, currency)]));
  };
  const total = (values) => values.reduce((sum, v) => sum.plus(v), new Big(0));
  const asText = (byMethod) =>
    Object.fromEntries(Object.entries(byMethod).map(([m, v]) => [m, money(v)]));

  const takings = sumBy(sales.flatMap((s) => s.tenders), TENDER_METHODS, true);
  const collected = sumBy(payments, PAYMENT_METHODS);
  const spent = sumBy(expenses, PAYMENT_METHODS);
  const moneyIn = Object.fromEntries(PAYMENT_METHODS.map((m) => [m, takings[m].plus(collected[m])]));

  let profit = new Big(0);
  let revenueCounted = new Big(0);
  let linesWithoutCost = 0;
  for (const sale of sales) {
    for (const line of sale.lines) {
      if (line.cost_price === null || line.cost_price === undefined) {
        linesWithoutCost += 1;
        continue;
      }
      const cost = roundMoney(new Big(line.quantity).times(line.cost_price), currency);
      profit = profit.plus(new Big(line.line_total).minus(cost));
      revenueCounted = revenueCounted.plus(line.line_total);
    }
  }

  return {
    sales: { count: sales.length, total: money(total(sales.map((s) => s.total))) },
    takings: asText(takings),
    credit_given: money(takings.credit),
    debts_collected: {
      count: payments.length,
      total: money(total(Object.values(collected))),
      by_method: asText(collected),
    },
    expenses: {
      count: expenses.length,
      total: money(total(Object.values(spent))),
      by_method: asText(spent),
    },
    money_in: { total: money(total(Object.values(moneyIn))), by_method: asText(moneyIn) },
    cash_expected: money(moneyIn.cash.minus(spent.cash)),
    gross_profit: {
      amount: money(profit),
      revenue_counted: money(revenueCounted),
      lines_without_cost: linesWithoutCost,
      estimate_partial: linesWithoutCost > 0,
    },
  };
}
