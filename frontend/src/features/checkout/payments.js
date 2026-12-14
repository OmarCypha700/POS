import Big from "big.js";

import { formatAmount, parseAmount } from "@/domain/money";
import { allocateTenders } from "@/domain/sale";

/**
 * What the cashier has entered in the payment panel (step 3.1): one row per payment method
 * used. Rows are plain objects `{ key, method, amount, reference }` with `amount` as typed.
 * Recording the sale is done by offline/sales/record-sale.js, which checks it all again.
 */

let nextKey = 1;

export function newPayment(method = "cash", amount = "") {
  nextKey += 1;
  return { key: `p${nextKey}`, method, amount, reference: "" };
}

export function initialPayments() {
  return [newPayment("cash")];
}

/**
 * Totals for the payment panel. `customer` is the customer named on the sale, if any: an
 * amount on credit needs one (step 3.3).
 * @returns {{ entries: object[], invalid: boolean, allocation: ReturnType<typeof allocateTenders>,
 *   due: string, credit: string, canComplete: boolean, problem: string | null }}
 */
export function paymentSummary(total, payments, currency, { customer = null } = {}) {
  let invalid = false;
  const entries = [];
  for (const row of payments) {
    if (String(row.amount).trim() === "") continue;
    const amount = parseAmount(row.amount, currency);
    if (amount === null || new Big(amount).lte(0)) {
      invalid = true;
      continue;
    }
    entries.push({ method: row.method, amount, ...(row.payment_attempt_id ? { payment_attempt_id: row.payment_attempt_id } : {}) });
  }
  const allocation = allocateTenders(total, entries, currency);
  const owing = new Big(total).minus(allocation.tendered);
  const due = formatAmount(owing.lt(0) ? 0 : owing, currency);
  const creditTotal = entries
    .filter((e) => e.method === "credit")
    .reduce((sum, e) => sum.plus(e.amount), new Big(0));
  let problem = null;
  if (invalid) problem = "Check the amounts: one is not a valid amount.";
  else if (allocation.non_cash_over_total) {
    problem = creditTotal.gt(0)
      ? "Credit, mobile money, card and bank amounts can't be more than the total. Only cash gives change."
      : "Mobile money, card and bank payments can't be more than the total. Only cash gives change.";
  } else if (creditTotal.gt(0) && !customer) {
    problem = "Choose the customer who will owe the amount on credit.";
  }
  return {
    entries,
    invalid,
    allocation,
    due,
    credit: formatAmount(creditTotal, currency),
    canComplete: entries.length > 0 && !problem && allocation.paid_in_full,
    problem,
  };
}

/** Add a row for another method, pre-filled with what is still owed. */
export function addPayment(payments, total, currency) {
  const { due } = paymentSummary(total, payments, currency);
  const used = new Set(payments.map((p) => p.method));
  const method = ["momo", "cash", "card", "bank_transfer"].find((m) => !used.has(m)) ?? "cash";
  return [...payments, newPayment(method, new Big(due).gt(0) ? due : "")];
}

export function removePayment(payments, key) {
  const rest = payments.filter((p) => p.key !== key || p.payment_attempt_id);
  return rest.length ? rest : initialPayments();
}

/** Add a payment the provider confirmed (step 6.3), first. Empty rows are dropped; the
 * confirmed row is never changed or removed. */
export function addConfirmedPayment(payments, row) {
  const others = payments.filter((p) => !p.payment_attempt_id && String(p.amount).trim() !== "");
  return [...payments.filter((p) => p.payment_attempt_id), row, ...others];
}

export function hasConfirmedPayment(payments) {
  return payments.some((p) => p.payment_attempt_id);
}

export function updatePayment(payments, key, changes) {
  return payments.map((p) => (p.key === key && !p.payment_attempt_id ? { ...p, ...changes } : p));
}

/**
 * Switch a row to another method. A non-cash payment is usually for exactly what is owed,
 * so an empty amount is filled in with it.
 */
export function changeMethod(payments, key, method, total, currency) {
  const others = payments.filter((p) => p.key !== key);
  const row = payments.find((p) => p.key === key);
  let amount = row.amount;
  if (method !== "cash" && String(amount).trim() === "") {
    amount = paymentSummary(total, others, currency).due;
    if (new Big(amount).lte(0)) amount = "";
  }
  const reference = method === "cash" || method === "credit" ? "" : row.reference;
  return updatePayment(payments, key, { method, amount, reference });
}

/** "Split" adds another way to pay: there must be something on the sale to pay for. */
export function canSplit(lineCount, total) {
  return lineCount > 0 && new Big(total).gt(0);
}
