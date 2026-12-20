import Big from "big.js";

import { formatMoney } from "@/domain/money";

/**
 * Pure helpers for the suppliers screen (step 4.7). The server checks and computes every
 * figure again; these only show what will be recorded before it is sent.
 */

const toBig = (value) => {
  try {
    const text = String(value ?? "").trim();
    return text === "" ? null : new Big(text);
  } catch {
    return null;
  }
};

/** Lines ready to send, or { error } naming the first problem. `needCost`: goods received. */
export function cleanLines(rows, { needCost, batches = false }) {
  const lines = [];
  for (const row of rows) {
    const quantity = toBig(row.quantity);
    if (quantity === null || quantity.lte(0)) return { error: `Type how many ${row.name}.` };
    const cost = toBig(row.unit_cost);
    if (String(row.unit_cost ?? "").trim() !== "" && (cost === null || cost.lt(0))) {
      return { error: `The cost of ${row.name} is not a number.` };
    }
    if (needCost && cost === null && !row.costFromOrder) return { error: `Type the cost of ${row.name}.` };
    const batched = batches && row.track_batches;
    const number = String(row.batch_number ?? "").trim();
    if (batched && (!number || !row.expiry_date)) {
      return { error: `Give the batch number and expiry date of ${row.name}.` };
    }
    lines.push({
      ...(batched ? { batch_number: number, expiry_date: row.expiry_date } : {}),
      variant: row.variant,
      quantity: quantity.toString(),
      ...(cost !== null ? { unit_cost: cost.toString() } : {}),
    });
  }
  if (!lines.length) return { error: "Add at least one product." };
  return { lines };
}

/** Sum of quantity x cost for rows with both, rounded to 2 places (as the server does). */
export function linesTotal(rows) {
  let total = new Big(0);
  for (const row of rows) {
    const quantity = toBig(row.quantity);
    const typed = String(row.unit_cost ?? "").trim();
    const cost = toBig(typed !== "" ? typed : row.agreed_cost);
    if (quantity && cost) total = total.plus(quantity.times(cost));
  }
  return total.round(2, Big.roundHalfUp).toFixed(2);
}

/** Rows for receiving against an order: what is still expected, at the agreed cost. */
export function rowsFromOrder(order) {
  return order.lines
    .filter((line) => new Big(line.quantity_outstanding).gt(0))
    .map((line) => ({
      variant: line.variant,
      ...(line.track_batches ? { track_batches: true } : {}),
      name: line.variant_name ? `${line.product_name} (${line.variant_name})` : line.product_name,
      quantity: new Big(line.quantity_outstanding).toString(),
      unit_cost: "",
      agreed_cost: line.unit_cost,
      costFromOrder: line.unit_cost != null,
    }));
}

/** "You owe GHS 300.00", "They owe you GHS 20.00" or "Nothing owed". */
export function balanceText(balance, currency) {
  const value = new Big(balance ?? 0);
  if (value.eq(0)) return "Nothing owed";
  return value.gt(0)
    ? `You owe ${formatMoney(value.toString(), currency)}`
    : `They owe you ${formatMoney(value.abs().toString(), currency)}`;
}

export const ORDER_STATUS = {
  draft: "Draft",
  ordered: "Sent to supplier",
  partly_received: "Partly received",
  received: "Received",
  closed: "Closed",
  cancelled: "Cancelled",
};

export const LEDGER_KIND = {
  opening_balance: "Owed when added",
  goods_received: "Goods received",
  payment: "Payment",
};

export const PAYMENT_METHODS = [
  { value: "cash", label: "Cash" },
  { value: "momo", label: "Mobile money" },
  { value: "bank_transfer", label: "Bank transfer" },
  { value: "cheque", label: "Cheque" },
  { value: "other", label: "Other" },
];
