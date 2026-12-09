import Big from "big.js";

import { formatAmount } from "./money";

/**
 * The cash expected in the drawer at the end of a till shift (step 4.1). Must give the same
 * result as backend/apps/cash_management/calc.py for contracts/test-vectors/shift-cash.json
 * (ADR-043).
 *
 * expected = float + cash sales (cash handed over - change) + cash debt payments + pay-ins
 *            - payouts - drops - cash refunds (voids and returns, step 4.4) - cash expenses
 * Only cash counts: MoMo, card, bank and credit never enter the drawer.
 */

export const MOVEMENT_KINDS = ["pay_in", "payout", "drop"];

/**
 * @param {{ currency: string, opening_float: string,
 *   sales: {tenders: {method: string, amount: string, change?: string}[]}[],
 *   payments: {method: string, amount: string}[],
 *   expenses: {method: string, amount: string}[],
 *   movements: {kind: "pay_in"|"payout"|"drop", amount: string}[],
 *   refunds?: {method: string, amount: string}[] }} shift
 */
export function expectedCash({ currency, opening_float, sales, payments, expenses, movements, refunds = [] }) {
  const sum = (values) => values.reduce((total, v) => total.plus(v), new Big(0));
  const cashSales = sum(
    sales.flatMap((s) => s.tenders.filter((t) => t.method === "cash").map((t) => new Big(t.amount).minus(t.change || 0))),
  );
  const cashPayments = sum(payments.filter((p) => p.method === "cash").map((p) => p.amount));
  const cashExpenses = sum(expenses.filter((e) => e.method === "cash").map((e) => e.amount));
  const cashRefunds = sum(refunds.filter((r) => r.method === "cash").map((r) => r.amount));
  const byKind = Object.fromEntries(MOVEMENT_KINDS.map((k) => [k, new Big(0)]));
  for (const m of movements) {
    if (!(m.kind in byKind)) throw new Error(`unknown cash movement kind ${m.kind}`);
    byKind[m.kind] = byKind[m.kind].plus(m.amount);
  }
  const expected = new Big(opening_float)
    .plus(cashSales)
    .plus(cashPayments)
    .plus(byKind.pay_in)
    .minus(byKind.payout)
    .minus(byKind.drop)
    .minus(cashRefunds)
    .minus(cashExpenses);
  const money = (value) => formatAmount(value, currency);
  return {
    opening_float: money(opening_float),
    cash_sales: money(cashSales),
    cash_debt_payments: money(cashPayments),
    pay_ins: money(byKind.pay_in),
    payouts: money(byKind.payout),
    drops: money(byKind.drop),
    cash_refunds: money(cashRefunds),
    cash_expenses: money(cashExpenses),
    sales_count: sales.length,
    expected: money(expected),
  };
}

/** counted - expected: positive is over, negative is short. */
export function cashDifference({ currency, counted, expected }) {
  return formatAmount(new Big(counted).minus(expected), currency);
}
