import Big from "big.js";

import { minorUnits, roundMoney } from "./money";

/**
 * Cash-sale totals, Phase 2 (no tax or discount). Must give exactly the same results as
 * backend/apps/sales/calc.py for contracts/test-vectors/sale-totals.json (ADR-043).
 * The server recomputes and its figures are the ones stored; this is for the till screen
 * and for offline sales.
 *
 * @param {{quantity: string, unit_price: string}[]} lines
 * @param {string} tendered
 * @param {string} currency
 * @returns {{line_totals: string[], subtotal: string, total: string, change: string}}
 */
export function computeTotals(lines, tendered, currency) {
  const places = minorUnits(currency);
  const lineTotals = lines.map((line) =>
    roundMoney(new Big(line.quantity).times(new Big(line.unit_price)), currency),
  );
  const subtotal = lineTotals.reduce((sum, t) => sum.plus(t), new Big(0));
  const total = subtotal;
  let change = roundMoney(new Big(tendered || "0").minus(total), currency);
  if (change.lt(0)) change = new Big(0);
  return {
    line_totals: lineTotals.map((t) => t.toFixed(places)),
    subtotal: subtotal.toFixed(places),
    total: total.toFixed(places),
    change: change.toFixed(places),
  };
}

/** True when the cash handed over covers the total. */
export function isFullyPaid(total, tendered) {
  return new Big(tendered || "0").gte(new Big(total));
}

/** Payment methods (step 3.1). Only cash is counted in the drawer and can give change. */
export const PAYMENT_METHODS = ["cash", "momo", "card", "bank_transfer"];

/** What a sale can be settled with: the payment methods, or credit (step 3.3). */
export const TENDER_METHODS = [...PAYMENT_METHODS, "credit"];

export const PAYMENT_LABELS = {
  cash: "Cash",
  momo: "Mobile money",
  card: "Card",
  bank_transfer: "Bank transfer",
  credit: "On credit",
};

/** MoMo, card and bank transfer are recorded by the cashier, never checked by the app.
 * Credit is not money received at all, so it is not "recorded". */
export function isRecordedMethod(method) {
  return method !== "cash" && method !== "credit";
}

/**
 * Split a payment across methods. Must give exactly the same results as
 * backend/apps/sales/calc.py `allocate_tenders` for the `tender_cases` in
 * contracts/test-vectors/sale-totals.json (ADR-043).
 *
 * Only cash can give change: change = min(max(tendered - total, 0), cash), handed back from
 * the cash tenders in the order given.
 *
 * @param {string} total
 * @param {{method: string, amount: string}[]} tenders
 * @param {string} currency
 */
export function allocateTenders(total, tenders, currency) {
  const places = minorUnits(currency);
  const zero = new Big(0);
  const due = roundMoney(total, currency);
  const amounts = tenders.map((t) => ({ method: t.method, amount: roundMoney(t.amount, currency) }));
  const tendered = amounts.reduce((sum, t) => sum.plus(t.amount), zero);
  const cash = amounts.filter((t) => t.method === "cash").reduce((sum, t) => sum.plus(t.amount), zero);
  const nonCash = tendered.minus(cash);
  let change = tendered.minus(due);
  if (change.lt(0)) change = zero;
  if (change.gt(cash)) change = cash;
  let remaining = change;
  const tenderChanges = amounts.map((t) => {
    if (t.method !== "cash") return zero.toFixed(places);
    const given = remaining.lt(t.amount) ? remaining : t.amount;
    remaining = remaining.minus(given);
    return given.toFixed(places);
  });
  return {
    tendered: tendered.toFixed(places),
    cash: cash.toFixed(places),
    non_cash: nonCash.toFixed(places),
    change: change.toFixed(places),
    tender_changes: tenderChanges,
    paid_in_full: tendered.gte(due),
    non_cash_over_total: nonCash.gt(due),
  };
}

/** "Cash", "Mobile money + Cash"... for lists of sales. */
export function methodsLabel(tenders) {
  const methods = [...new Set((tenders ?? []).map((t) => t.method))];
  return methods.map((m) => PAYMENT_LABELS[m] ?? m).join(" + ");
}
