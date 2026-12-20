import Big from "big.js";

import { formatAmount, minorUnits, parseAmount, roundMoney } from "@/domain/money";
import { DiscountError, priceSale } from "@/domain/sale";

/**
 * Cart rules for the till, as pure functions (tested in cart.test.js).
 * A cart is an array of { item: SellableItem, quantity: string, discount?: {type, value} }.
 * Quantities stay strings so the cashier can type freely; recordSale validates them when the
 * sale is completed.
 */

const VALID_QTY = /^\d{1,11}(\.\d{1,3})?$/;

export function isValidQuantity(quantity) {
  return VALID_QTY.test(String(quantity)) && new Big(quantity).gt(0);
}

export function addItem(cart, item, quantity = "1") {
  const existing = cart.find((line) => line.item.variant_id === item.variant_id);
  if (!existing) return [...cart, { item, quantity: String(quantity) }];
  return cart.map((line) =>
    line === existing && isValidQuantity(line.quantity)
      ? { ...line, quantity: new Big(line.quantity).plus(quantity).toFixed() }
      : line,
  );
}

export function setQuantity(cart, variantId, quantity) {
  return cart.map((line) =>
    line.item.variant_id === variantId ? { ...line, quantity: String(quantity) } : line,
  );
}

export function changeQuantity(cart, variantId, delta) {
  return cart.flatMap((line) => {
    if (line.item.variant_id !== variantId) return [line];
    const current = isValidQuantity(line.quantity) ? new Big(line.quantity) : new Big(0);
    const next = current.plus(delta);
    return next.lte(0) ? [] : [{ ...line, quantity: next.toFixed() }];
  });
}

/** The batch the cashier chose to sell from first; null for the earliest expiry. */
export function setBatch(cart, variantId, batchId) {
  return cart.map((line) => {
    if (line.item.variant_id !== variantId) return line;
    const { batch_id: _old, ...rest } = line;
    return batchId ? { ...rest, batch_id: batchId } : rest;
  });
}

export function removeLine(cart, variantId) {
  return cart.filter((line) => line.item.variant_id !== variantId);
}

/**
 * Totals for display, with discounts (step 4.3). Lines with an invalid quantity count as
 * zero until fixed. A discount that does not fit (more than the line, say) is reported in
 * `discount_error` and left out of the figures until it is fixed; it never throws.
 */
export function cartTotals(cart, tendered, currency, saleDiscount = null) {
  const lines = cart.map((line) => ({
    quantity: isValidQuantity(line.quantity) ? line.quantity : "0",
    unit_price: formatAmount(line.item.price, currency),
    discount: line.discount ?? null,
  }));
  let priced;
  let discountError = null;
  try {
    priced = priceSale(lines, currency, saleDiscount);
  } catch (error) {
    if (!(error instanceof DiscountError)) throw error;
    discountError = { code: error.code, message: error.message, lineNo: error.lineNo };
    priced = priceSale(lines.map((l) => ({ ...l, discount: null })), currency, null);
  }
  let change = roundMoney(new Big(tendered || "0").minus(priced.total), currency);
  if (change.lt(0)) change = new Big(0);
  return { ...priced, change: change.toFixed(minorUnits(currency)), discount_error: discountError };
}

export function setLineDiscount(cart, variantId, discount) {
  return cart.map((line) =>
    line.item.variant_id === variantId ? { ...line, discount: discount ?? null } : line,
  );
}

const PERCENT = /^\d{1,3}(\.\d{1,2})?$/;

/**
 * What the cashier typed as a discount: {type, value}, null for "none" (empty or 0), or
 * {error} when it is not a valid percentage (0–100, 2 decimals) or amount.
 */
export function parseDiscount(type, input, currency) {
  const text = String(input ?? "").trim().replace(/,/g, "").replace(/%$/, "");
  if (text === "") return null;
  if (type === "percent") {
    if (!PERCENT.test(text) || new Big(text).gt(100)) return { error: "Enter a percentage from 0 to 100." };
    return new Big(text).eq(0) ? null : { type, value: new Big(text).toFixed() };
  }
  const amount = parseAmount(text, currency);
  if (amount === null) return { error: "Enter an amount, like 2.50." };
  return new Big(amount).eq(0) ? null : { type: "amount", value: amount };
}

/** True when the cart's biggest discount is above the seller's limit (null = no limit). */
export function discountOverLimit(totals, limit) {
  if (limit === null || limit === undefined) return false;
  return new Big(totals.max_discount_percent).gt(new Big(limit));
}

/** "10%" or "GHS 2.00", for buttons and receipts. */
export function discountLabel(discount, currency) {
  if (!discount) return "";
  return discount.type === "percent"
    ? `${new Big(discount.value).toFixed()}%`
    : `${currency} ${formatAmount(discount.value, currency)}`;
}

/** "Only 3 in stock" when the cart asks for more than this branch has on record. Selling
 * is still allowed (doc 11 D4); the server raises a conflict for the manager. */
export function stockWarning(line) {
  const { item, quantity } = line;
  if (!item.track_stock || item.on_hand === null || !isValidQuantity(quantity)) return null;
  const onHand = new Big(item.on_hand);
  if (new Big(quantity).lte(onHand)) return null;
  if (onHand.lte(0)) return "None in stock on record";
  return `Only ${onHand.toFixed()} in stock on record`;
}

const ROUNDING_STEPS = [1, 5, 10, 20, 50, 100, 200];

/** Likely cash amounts above the total, e.g. total 37.50 → ["40.00", "50.00", "100.00"]. */
export function suggestedCash(total, currency, count = 3) {
  const t = new Big(total);
  if (t.lte(0)) return [];
  const amounts = [];
  for (const step of ROUNDING_STEPS) {
    const rounded = t.div(step).round(0, Big.roundUp).times(step);
    if (rounded.gt(t) && !amounts.some((a) => a.eq(rounded))) amounts.push(rounded);
  }
  return amounts.slice(0, count).map((a) => a.toFixed(minorUnits(currency)));
}

/** Amount still owed when the cash received is short; "0.00" when fully paid. */
export function amountDue(total, paid, currency) {
  const due = new Big(total).minus(new Big(paid || "0"));
  return formatAmount(due.lt(0) ? 0 : due, currency);
}

/** Quantity for display without trailing zeros, e.g. "24.000" → "24", "0.250" → "0.25". */
export function formatQuantity(quantity) {
  return new Big(quantity).toFixed();
}

export function isOutOfStock(onHand) {
  return onHand !== null && new Big(onHand).lte(0);
}

/**
 * The till's "running low" line. Products carry no reorder level of their own yet, so one
 * figure serves them all: this many or fewer, of whatever unit the product is sold in.
 */
export const LOW_STOCK_AT = 5;

/** "out", "low" or "ok" for the stock on record; null when it is not known. */
export function stockLevel(onHand) {
  if (onHand === null) return null;
  if (isOutOfStock(onHand)) return "out";
  return new Big(onHand).lte(LOW_STOCK_AT) ? "low" : "ok";
}
