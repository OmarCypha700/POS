import { formatAmount } from "@/domain/money";
import { PAYMENT_LABELS } from "@/domain/sale";

import { formatQuantity, isValidQuantity } from "@/features/checkout/cart";

/**
 * What the customer's screen is told (doc 29 §4.1-4.3, ADR-064). The till builds a snapshot
 * from the cart and payments and the display only draws it.
 *
 * The snapshot is made from an ALLOW-LIST: every field is named below, and `allowList` drops
 * anything else, both when the till sends and when the display receives. A field added to
 * the cart or a payment later is therefore never shown by accident. Nothing here takes the
 * customer on the sale, the seller, cost prices, stock, receipt numbers or warnings, so none
 * of them can reach the screen.
 */

export const SNAPSHOT_VERSION = 1;
export const PHASES = ["idle", "selling", "paying", "paid", "thanks"];

const MAX_ITEMS = 200;
const MAX_TEXT = 120;

const TOP_FIELDS = ["v", "phase", "currency", "items", "subtotal", "discount_total", "total", "payments", "paid", "change", "due", "qr_url"];
const ITEM_FIELDS = ["name", "quantity", "unit_price", "line_total", "discount"];
const PAYMENT_FIELDS = ["label", "amount"];

export const IDLE_SNAPSHOT = Object.freeze({ v: SNAPSHOT_VERSION, phase: "idle" });

const text = (value) => String(value ?? "").slice(0, MAX_TEXT);
const money = (value, currency) => formatAmount(value ?? "0", currency);

function pick(source, fields) {
  const out = {};
  for (const field of fields) if (source[field] !== undefined) out[field] = source[field];
  return out;
}

/** Only an ordinary web address can become a QR code on the screen. */
function safeUrl(value) {
  try {
    const url = new URL(String(value));
    return url.protocol === "https:" || url.protocol === "http:" ? url.href : undefined;
  } catch {
    return undefined;
  }
}

/**
 * Keep only the allowed fields, with the right shapes, from anything (a built snapshot or a
 * message from the channel). Unknown phases become "idle"; a bad snapshot becomes idle.
 */
export function allowList(raw) {
  if (!raw || typeof raw !== "object" || raw.v !== SNAPSHOT_VERSION || !PHASES.includes(raw.phase)) {
    return { ...IDLE_SNAPSHOT };
  }
  const snapshot = pick(raw, TOP_FIELDS);
  if (raw.items !== undefined) {
    snapshot.items = (Array.isArray(raw.items) ? raw.items : []).slice(0, MAX_ITEMS).map((item) => {
      const picked = pick(item ?? {}, ITEM_FIELDS);
      if (picked.name !== undefined) picked.name = text(picked.name);
      return picked;
    });
  }
  if (raw.payments !== undefined) {
    snapshot.payments = (Array.isArray(raw.payments) ? raw.payments : []).slice(0, 20).map((payment) => {
      const picked = pick(payment ?? {}, PAYMENT_FIELDS);
      if (picked.label !== undefined) picked.label = text(picked.label);
      return picked;
    });
  }
  if (snapshot.qr_url !== undefined) {
    const url = safeUrl(snapshot.qr_url);
    if (url) snapshot.qr_url = url;
    else delete snapshot.qr_url;
  }
  if (snapshot.currency !== undefined) snapshot.currency = text(snapshot.currency).slice(0, 3);
  return snapshot;
}

/**
 * The snapshot for the sale in progress.
 * @param {object} input
 * @param {Array<{item: {name: string, price: string}, quantity: string, discount?: object}>} input.cart
 * @param {object} input.totals    cartTotals(...) of the cart
 * @param {object} input.payment   paymentSummary(...) of the payments
 * @param {string} input.currency
 * @param {string} [input.qrUrl]   the provider's checkout address while the customer is paying by QR code
 */
export function buildSnapshot({ cart, totals, payment, currency, qrUrl }) {
  if (!cart.length) return { ...IDLE_SNAPSHOT };
  const items = cart.map((line, index) => ({
    name: text(line.item.name),
    quantity: isValidQuantity(line.quantity) ? formatQuantity(line.quantity) : "0",
    unit_price: money(line.item.price, currency),
    line_total: money(totals.net_line_totals[index], currency),
    ...(Number(totals.line_discounts[index]) > 0 ? { discount: money(totals.line_discounts[index], currency) } : {}),
  }));
  const paying = payment.entries.length > 0;
  const paidInFull = paying && !payment.problem && payment.allocation.paid_in_full;
  const phase = paidInFull ? "paid" : paying ? "paying" : "selling";
  return allowList({
    v: SNAPSHOT_VERSION,
    phase,
    currency,
    items,
    subtotal: money(totals.subtotal, currency),
    ...(Number(totals.discount_total) > 0 ? { discount_total: money(totals.discount_total, currency) } : {}),
    total: money(totals.total, currency),
    payments: payment.entries.map((entry) => ({
      label: PAYMENT_LABELS[entry.method] ?? entry.method,
      amount: money(entry.amount, currency),
    })),
    ...(paying ? { paid: money(payment.allocation.tendered, currency) } : {}),
    ...(paidInFull ? { change: money(payment.allocation.change, currency) } : {}),
    ...(paying && !paidInFull ? { due: money(payment.due, currency) } : {}),
    ...(qrUrl && phase !== "paid" ? { qr_url: qrUrl } : {}),
  });
}

/** The thank-you screen after a sale is saved. */
export function thanksSnapshot({ total, currency }) {
  return allowList({ v: SNAPSHOT_VERSION, phase: "thanks", currency, total: money(total, currency) });
}
