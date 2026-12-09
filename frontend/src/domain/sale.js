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

export class DiscountError extends Error {
  constructor(code, message, lineNo = null) {
    super(message);
    this.name = "DiscountError";
    this.code = code; // invalid_discount | discount_too_large
    this.lineNo = lineNo;
  }
}

const HUNDRED = new Big(100);

/** Money off `base` for { type: "percent"|"amount", value }; never more than base. */
function discountAmount(discount, base, currency, what, lineNo = null) {
  if (!discount) return roundMoney(0, currency);
  let value;
  try {
    value = new Big(discount.value);
  } catch {
    throw new DiscountError("invalid_discount", `${what}: enter a number.`, lineNo);
  }
  let amount;
  if (discount.type === "percent") {
    if (value.lt(0) || value.gt(HUNDRED)) {
      throw new DiscountError("invalid_discount", `${what}: a percentage must be 0 to 100.`, lineNo);
    }
    amount = roundMoney(base.times(value).div(HUNDRED), currency);
  } else if (discount.type === "amount") {
    amount = roundMoney(value, currency);
    if (amount.lt(0)) throw new DiscountError("invalid_discount", `${what}: the discount cannot be negative.`, lineNo);
  } else {
    throw new DiscountError("invalid_discount", `${what}: unknown discount type "${discount.type}".`, lineNo);
  }
  if (amount.gt(base)) {
    throw new DiscountError("discount_too_large", `${what}: the discount is more than the price.`, lineNo);
  }
  return amount;
}

/** Split `amount` over `weights` to the minor unit by largest remainder (see the vectors). */
function spread(amount, weights, currency) {
  const unit = new Big(1).div(new Big(10).pow(minorUnits(currency)));
  const total = weights.reduce((sum, w) => sum.plus(w), new Big(0));
  if (amount.eq(0) || total.eq(0)) return weights.map(() => new Big(0));
  // Big divides to 20 places by default; plenty for money, and both sides agree on order.
  const exact = weights.map((w) => amount.times(w).div(total));
  const shares = exact.map((e) => e.div(unit).round(0, Big.roundDown).times(unit));
  const left = Number(amount.minus(shares.reduce((s, v) => s.plus(v), new Big(0))).div(unit).round(0));
  const order = weights
    .map((_, i) => i)
    .sort((a, b) => {
      const diff = exact[b].minus(shares[b]).cmp(exact[a].minus(shares[a]));
      return diff !== 0 ? diff : a - b;
    });
  for (const i of order.slice(0, left)) shares[i] = shares[i].plus(unit);
  return shares;
}

/**
 * Totals with discounts (step 4.3). Must give exactly the same results as
 * backend/apps/sales/calc.py `price_sale` for contracts/test-vectors/discounts.json (ADR-043).
 * Line discounts come off each line first; a sale discount comes off what is left and is
 * spread over the lines, so each line knows what it finally cost.
 *
 * @param {{quantity: string, unit_price: string, discount?: {type: string, value: string}|null}[]} lines
 * @param {string} currency
 * @param {{type: string, value: string}|null} [saleDiscount]
 */
export function priceSale(lines, currency, saleDiscount = null) {
  const places = minorUnits(currency);
  const zero = new Big(0);
  const gross = lines.map((line) => roundMoney(new Big(line.quantity).times(new Big(line.unit_price)), currency));
  const own = lines.map((line, i) => discountAmount(line.discount, gross[i], currency, `Line ${i + 1}`, i + 1));
  const afterLines = gross.map((g, i) => g.minus(own[i]));
  const remaining = afterLines.reduce((sum, a) => sum.plus(a), zero);
  const whole = discountAmount(saleDiscount, remaining, currency, "Sale discount");
  const shares = spread(whole, afterLines, currency);
  const net = afterLines.map((a, i) => a.minus(shares[i]));
  const subtotal = gross.reduce((sum, g) => sum.plus(g), zero);
  const discountTotal = own.reduce((sum, d) => sum.plus(d), zero).plus(whole);
  const rates = gross
    .map((g, i) => (g.gt(0) ? own[i].plus(shares[i]).times(HUNDRED).div(g).round(2, Big.roundHalfUp) : null))
    .filter((r) => r !== null);
  const max = rates.reduce((m, r) => (r.gt(m) ? r : m), zero);
  const fmt = (v) => v.toFixed(places);
  return {
    line_totals: gross.map(fmt),
    line_discounts: own.map(fmt),
    sale_discount_shares: shares.map(fmt),
    net_line_totals: net.map(fmt),
    subtotal: fmt(subtotal),
    sale_discount: fmt(whole),
    discount_total: fmt(discountTotal),
    total: fmt(subtotal.minus(discountTotal)),
    max_discount_percent: max.toFixed(2),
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

/** A tender is recorded (typed in, not verified) unless it is cash, credit, or a payment the
 * provider confirmed to the server (step 6.3). */
export function isRecordedTender(tender) {
  return isRecordedMethod(tender.method) && !tender.payment_attempt_id;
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
