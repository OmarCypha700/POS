import Big from "big.js";

import { formatAmount, roundMoney } from "./money";
import { TENDER_METHODS } from "./sale";

/**
 * Voids and returns (step 4.4). Must give the same results as backend/apps/sales/calc.py
 * (`return_amounts`, `paid_by_method`, `refund_check`) for
 * contracts/test-vectors/reversals.json (ADR-043).
 *
 * - A returned item is worth round(net x (already + q) / sold) - round(net x already / sold),
 *   so returning a line bit by bit always adds up to exactly what it finally cost.
 * - Refunds go back the way the customer paid, or in cash (D6). MoMo, card, bank and credit
 *   refunds are each limited to what was paid that way; cash only by the total.
 */

export class ReturnError extends Error {
  constructor(message, code = "invalid_return") {
    super(message);
    this.name = "ReturnError";
    this.code = code;
  }
}

/**
 * @param {{quantity: string, net_total: string}[]} lines  the sale's lines
 * @param {string[]} already  quantity already returned per line
 * @param {{line: number, quantity: string}[]} items  what comes back now
 */
export function returnAmounts(lines, already, items, currency) {
  const seen = new Set();
  const amounts = items.map((item) => {
    const index = item.line;
    if (!(index >= 0 && index < lines.length) || seen.has(index)) {
      throw new ReturnError("A returned item names an unknown line, or the same line twice.");
    }
    seen.add(index);
    const sold = new Big(lines[index].quantity);
    const net = new Big(lines[index].net_total);
    const before = new Big(already[index] || 0);
    const quantity = new Big(item.quantity);
    if (quantity.lte(0) || quantity.gt(sold)) {
      throw new ReturnError(`Line ${index + 1}: a return must be more than 0 and at most ${sold}.`);
    }
    return roundMoney(net.times(before.plus(quantity)).div(sold), currency).minus(
      roundMoney(net.times(before).div(sold), currency),
    );
  });
  const total = amounts.reduce((sum, a) => sum.plus(a), new Big(0));
  return {
    line_amounts: amounts.map((a) => formatAmount(a, currency)),
    refund_total: formatAmount(total, currency),
  };
}

/** What a sale took per method, net of change. */
export function paidByMethod(tenders, currency) {
  const paid = Object.fromEntries(TENDER_METHODS.map((m) => [m, new Big(0)]));
  for (const t of tenders) paid[t.method] = paid[t.method].plus(t.amount).minus(t.change || 0);
  return Object.fromEntries(TENDER_METHODS.map((m) => [m, formatAmount(paid[m], currency)]));
}

/**
 * Refunds against what was paid. `remaining` is what is left per method (and in total)
 * before these refunds; `over` lists the methods, and "total", these refunds go past.
 */
export function refundCheck(paid, refundedBefore, refunds, currency) {
  const amount = (value) => roundMoney(value || 0, currency);
  const now = Object.fromEntries(TENDER_METHODS.map((m) => [m, new Big(0)]));
  for (const r of refunds) now[r.method] = now[r.method].plus(amount(r.amount));
  const before = Object.fromEntries(TENDER_METHODS.map((m) => [m, amount(refundedBefore?.[m])]));
  const remaining = Object.fromEntries(
    TENDER_METHODS.map((m) => [m, amount(paid?.[m]).minus(before[m])]),
  );
  const sum = (values) => values.reduce((s, v) => s.plus(v), new Big(0));
  const over = TENDER_METHODS.filter((m) => m !== "cash" && now[m].gt(remaining[m]));
  const remainingTotal = sum(TENDER_METHODS.map((m) => amount(paid?.[m]))).minus(sum(Object.values(before)));
  if (sum(Object.values(now)).gt(remainingTotal)) over.push("total");
  return {
    remaining: {
      ...Object.fromEntries(TENDER_METHODS.map((m) => [m, formatAmount(remaining[m], currency)])),
      total: formatAmount(remainingTotal, currency),
    },
    over,
  };
}

/**
 * How the till suggests giving the money back (D6): first off the customer's debt (up to
 * what was on credit and what they still owe), then back by MoMo, card or bank up to what
 * was paid that way, and the rest in cash. `allCash`: everything not taken off a debt is
 * given in cash. Returns [{method, amount}] with amounts above zero.
 *
 * @param {{ amount: string, remaining: Record<string, string>, currency: string,
 *   customerOwes?: string|null, allCash?: boolean }} args
 */
export function proposeRefunds({ amount, remaining, currency, customerOwes = null, allCash = false }) {
  let left = new Big(amount);
  const out = [];
  const take = (method, cap) => {
    const value = left.lt(cap) ? left : new Big(cap);
    if (value.gt(0)) {
      out.push({ method, amount: formatAmount(value, currency) });
      left = left.minus(value);
    }
  };
  let creditCap = new Big(remaining.credit ?? 0);
  if (customerOwes !== null && customerOwes !== undefined) {
    const owes = new Big(customerOwes);
    creditCap = owes.lt(creditCap) ? (owes.gt(0) ? owes : new Big(0)) : creditCap;
  }
  take("credit", creditCap);
  if (!allCash) {
    for (const method of ["momo", "card", "bank_transfer"]) take(method, new Big(remaining[method] ?? 0));
  }
  if (left.gt(0)) out.push({ method: "cash", amount: formatAmount(left, currency) });
  return out;
}

/**
 * Does this void or refund need a manager's approval (D4)? Mirrors needs_approval on the
 * server for the till, which must know offline. With no rules cached (an older server) the
 * safe answer is yes. The server checks again when the void or return arrives.
 *
 * @param {{ rules: object|null|undefined, permissions?: string[], action: "sales.void"|"sales.refund",
 *   amount: string, ownMinutesAgo?: number|null }} args
 */
export function needsApproval({ rules, permissions = [], action, amount, ownMinutesAgo = null }) {
  const rule = rules?.[action];
  if (!rule) return true;
  if (!rule.is_active) return false;
  if (rule.threshold_amount !== null && rule.threshold_amount !== undefined) {
    if (new Big(amount).lte(rule.threshold_amount)) return false;
  }
  if (rule.grace_minutes !== null && rule.grace_minutes !== undefined && ownMinutesAgo !== null) {
    if (ownMinutesAgo <= rule.grace_minutes) return false;
  }
  return !permissions.includes("approvals.request.approve");
}
