import Big from "big.js";
import { v7 as uuidv7 } from "uuid";

import { formatAmount, parseAmount } from "@/domain/money";
import { allocateTenders, computeTotals, TENDER_METHODS } from "@/domain/sale";

import { creditSaleEntry } from "../customers/customers";
import { validateEvent } from "../sync/events";

/**
 * Record a completed sale on this device (doc 06 §4, doc 11 §4.2, doc 13 §4).
 *
 * ONE local transaction writes: the sale, its `sale.completed` outbox event, the next device
 * sequence number, and the local stock deduction. Either all of it is saved or none of it is,
 * so a sale can never exist without the event that will send it, or vice versa.
 *
 * @typedef {object} TillContext
 * @property {string} device_id
 * @property {string} register_id
 * @property {string} register_code
 * @property {string} branch_id
 * @property {string} branch_code
 * @property {string} currency
 * @property {string} seller_membership_id  who is signed in now: credited with the sale even
 *   if someone else's sign-in sends it later (ADR-050)
 *
 * @typedef {{ item: import("../catalogue").SellableItem, quantity: string }} CartLine
 */

export class SaleError extends Error {
  constructor(code, message) {
    super(message);
    this.name = "SaleError";
    this.code = code;
  }
}

const QUANTITY = /^\d{1,11}(\.\d{1,3})?$/;

function normaliseQuantity(value) {
  const text = String(value ?? "").trim();
  if (!QUANTITY.test(text) || new Big(text).lte(0)) {
    throw new SaleError("invalid_quantity", `"${value}" is not a valid quantity.`);
  }
  return new Big(text).toFixed();
}

export function receiptNumber(context, seq) {
  const device = context.device_id.replace(/-/g, "").slice(-4).toUpperCase();
  return `${context.branch_code}-${context.register_code}-${device}-${String(seq).padStart(6, "0")}`;
}

const REFERENCE_MAX = 100;

/**
 * Turn what the cashier entered into tenders. Entries with no amount are ignored, so an
 * empty extra row does not block the sale.
 * @param {{method: string, amount: string, reference?: string}[]} payments
 */
function normalisePayments(payments, currency) {
  const tenders = [];
  for (const entry of payments ?? []) {
    if (String(entry?.amount ?? "").trim() === "") continue;
    if (!TENDER_METHODS.includes(entry.method)) {
      throw new SaleError("invalid_method", `Unknown payment method "${entry.method}".`);
    }
    const amount = parseAmount(entry.amount, currency);
    if (amount === null || new Big(amount).lte(0)) {
      throw new SaleError("invalid_amount", `"${entry.amount}" is not a valid amount.`);
    }
    const reference = String(entry.reference ?? "").trim();
    if (reference.length > REFERENCE_MAX) {
      throw new SaleError("invalid_reference", `The reference is longer than ${REFERENCE_MAX} characters.`);
    }
    tenders.push({
      method: entry.method,
      amount,
      ...(entry.method !== "cash" && entry.method !== "credit" && reference ? { reference } : {}),
    });
  }
  return tenders;
}

/**
 * @param {{ repo: import("../repo").LocalRepository, context: TillContext, cart: CartLine[],
 *           payments?: {method: string, amount: string, reference?: string}[],
 *           tendered?: string, customerId?: string|null, now?: () => number }} args
 *   `payments` lists how the customer paid (cash, momo, card, bank_transfer, or credit; split
 *   allowed). `tendered` is shorthand for a single cash payment.
 *   `customerId` names the customer (required when any part is on credit, step 3.3). The
 *   credit part is added to what they owe in the same transaction as the sale.
 * @returns {Promise<object>} the saved local sale record
 */
export async function recordSale({ repo, context, cart, payments, tendered, customerId = null, now = Date.now }) {
  if (!context?.register_id) {
    throw new SaleError("no_register", "This device is not set up as a till.");
  }
  if (!context.seller_membership_id) {
    throw new SaleError("not_signed_in", "Sign in again before selling.");
  }
  if (!cart?.length) throw new SaleError("empty_cart", "Add at least one product.");
  const currency = context.currency;
  const entered = payments ?? [{ method: "cash", amount: tendered ?? "" }];
  const tenders = normalisePayments(entered, currency);
  if (!tenders.length) throw new SaleError("invalid_amount", "Enter the amount received.");
  const onCredit = tenders.filter((t) => t.method === "credit");
  if (onCredit.length && !customerId) {
    throw new SaleError("no_customer", "Choose the customer who will owe this amount.");
  }

  const lines = cart.map(({ item, quantity }) => ({
    id: uuidv7(),
    variant_id: item.variant_id,
    name: item.name,
    quantity: normaliseQuantity(quantity),
    unit_price: formatAmount(item.price, currency),
    price_version_id: item.price_version_id ?? null,
    track_stock: item.track_stock,
  }));
  const totals = computeTotals(lines, "0", currency);
  const payment = allocateTenders(totals.total, tenders, currency);
  if (!payment.paid_in_full) {
    throw new SaleError("payment_short", "The amount received is less than the total.");
  }
  if (payment.non_cash_over_total) {
    throw new SaleError(
      "non_cash_over_total",
      "Mobile money, card and bank payments cannot be more than the total. Only cash gives change.",
    );
  }

  const stores = ["meta", "sales", "outbox", "stock_levels", "customers", "customer_entries"];
  return repo.transaction(stores, async () => {
    const customer = customerId ? await repo.get("customers", customerId) : null;
    if (customerId && !customer) {
      throw new SaleError("unknown_customer", "This customer is not on this device.");
    }
    const seq = ((await repo.getMeta("device_seq")) ?? 0) + 1;
    const createdAt = new Date(now()).toISOString();
    const saleId = uuidv7();
    const eventId = uuidv7();
    const receiptNo = receiptNumber(context, seq);
    const saleTenders = tenders.map((t, i) => ({
      id: uuidv7(),
      ...t,
      change: payment.tender_changes[i],
    }));

    const event = {
      event_id: eventId,
      idempotency_key: eventId,
      type: "sale.completed",
      schema: 4,
      device_seq: seq,
      device_created_at: createdAt,
      payload: {
        sale: {
          id: saleId,
          register_id: context.register_id,
          seller_membership_id: context.seller_membership_id,
          receipt_no: receiptNo,
          currency,
          lines: lines.map(({ track_stock: _ignored, ...line }) => line),
          tenders: saleTenders,
          totals: { subtotal: totals.subtotal, total: totals.total },
          ...(customerId ? { customer_id: customerId } : {}),
        },
      },
    };
    const check = validateEvent(event);
    if (!check.valid) {
      // An app bug, not a user mistake: refuse to save rather than create a sale the
      // server will reject.
      throw new SaleError("invalid_event", `Sale could not be saved: ${check.error}`);
    }

    const sale = {
      id: saleId,
      device_seq: seq,
      receipt_no: receiptNo,
      created_at: createdAt,
      register_id: context.register_id,
      branch_id: context.branch_id,
      seller_membership_id: context.seller_membership_id,
      currency,
      lines: lines.map((line, i) => ({ ...line, line_total: totals.line_totals[i] })),
      tenders: saleTenders,
      tendered: payment.tendered,
      subtotal: totals.subtotal,
      total: totals.total,
      change: payment.change,
      customer_id: customerId,
      customer_name: customer?.name ?? null,
      // What the customer now owes for this sale ("0.00" when nothing was on credit).
      credit: formatAmount(
        onCredit.reduce((sum, t) => sum.plus(t.amount), new Big(0)).toFixed(),
        currency,
      ),
      sync_status: "pending", // pending → synced | needs_attention
      conflicts: [],
      event_id: eventId,
    };

    await repo.setMeta("device_seq", seq);
    await repo.put("sales", sale);
    if (onCredit.length) {
      await repo.put(
        "customer_entries",
        creditSaleEntry({ sale, customerId, amount: sale.credit, eventId }),
      );
    }
    await repo.put("outbox", {
      event_id: eventId,
      idempotency_key: eventId,
      device_seq: seq,
      created_at: createdAt,
      state: "pending", // pending → sending → acked | failed (retried) | requires_review
      attempts: 0,
      next_attempt_at: 0,
      last_error: null,
      result: null,
      event,
    });

    // Show the till the stock it will have once the server applies this sale. The next pull
    // replaces these numbers with the server's.
    for (const line of lines) {
      if (!line.track_stock) continue;
      const [level] = await repo.query("stock_levels", {
        index: "[variant_id+branch_id]",
        equals: [line.variant_id, context.branch_id],
      });
      if (level) {
        await repo.put("stock_levels", {
          ...level,
          on_hand: new Big(level.on_hand).minus(line.quantity).toFixed(3),
        });
      }
    }
    return sale;
  });
}

