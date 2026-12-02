import Big from "big.js";

import { formatAmount, minorUnits } from "@/domain/money";
import { computeTotals } from "@/domain/sale";

/**
 * Cart rules for the till, as pure functions (tested in cart.test.js).
 * A cart is an array of { item: SellableItem, quantity: string }. Quantities stay strings so
 * the cashier can type freely; recordSale validates them when the sale is completed.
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

export function removeLine(cart, variantId) {
  return cart.filter((line) => line.item.variant_id !== variantId);
}

/** Totals for display. Lines with an invalid quantity count as zero until fixed. */
export function cartTotals(cart, tendered, currency) {
  const lines = cart.map((line) => ({
    quantity: isValidQuantity(line.quantity) ? line.quantity : "0",
    unit_price: formatAmount(line.item.price, currency),
  }));
  return computeTotals(lines, tendered || "0", currency);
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
