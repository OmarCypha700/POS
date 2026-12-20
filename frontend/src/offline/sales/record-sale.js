import Big from "big.js";
import { v7 as uuidv7 } from "uuid";

import { formatAmount, parseAmount } from "@/domain/money";
import { allocateTenders, DiscountError, priceSale, TENDER_METHODS } from "@/domain/sale";

import { creditSaleEntry } from "../customers/customers";
import { openShiftId } from "../shifts/shifts";
import { validateEvent } from "../sync/events";
import { businessDate, planBatches } from "./batches";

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
 * @typedef {{ item: import("../catalogue").SellableItem, quantity: string,
 *   discount?: {type: "percent"|"amount", value: string}|null }} CartLine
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
      // Step 6.3: paid through the provider and confirmed to the server. The server checks it
      // again when the sale arrives; the till never decides on its own that it was paid.
      ...(entry.payment_attempt_id ? { payment_attempt_id: entry.payment_attempt_id } : {}),
    });
  }
  return tenders;
}

/**
 * @param {{ repo: import("../repo").LocalRepository, context: TillContext, cart: CartLine[],
 *           payments?: {method: string, amount: string, reference?: string}[],
 *           tendered?: string, customerId?: string|null, now?: () => number,
 *           saleDiscount?: {type: string, value: string}|null,
 *           approvals?: object[], saleId?: string }} args
 *   `payments` lists how the customer paid (cash, momo, card, bank_transfer, or credit; split
 *   allowed). `tendered` is shorthand for a single cash payment.
 *   `customerId` names the customer (required when any part is on credit, step 3.3). The
 *   credit part is added to what they owe in the same transaction as the sale.
 *   `saleDiscount` is a discount on the whole sale; a line's discount is on its cart line
 *   (step 4.3). `approvals` names approvals the sale relies on (a discount above the
 *   seller's limit); the server checks them and flags the sale if they do not cover it. An
 *   approval signed without internet (step 4.5) names the sale, so its id is made first and
 *   passed as `saleId`.
 * @returns {Promise<object>} the saved local sale record
 */
export async function recordSale({
  repo, context, cart, payments, tendered, customerId = null, now = Date.now, saleDiscount = null, approvals = [],
  saleId = uuidv7(),
}) {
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

  const lines = cart.map(({ item, quantity, discount, batch_id: chosenBatch }) => ({
    id: uuidv7(),
    variant_id: item.variant_id,
    name: item.name,
    quantity: normaliseQuantity(quantity),
    unit_price: formatAmount(item.price, currency),
    price_version_id: item.price_version_id ?? null,
    ...(discount ? { discount: { type: discount.type, value: String(discount.value) } } : {}),
    track_stock: item.track_stock,
    // Kept only until the batches are picked, inside the transaction.
    ...(context.batches_on && item.track_stock && item.track_batches
      ? { pick: { chosen: chosenBatch ?? null } }
      : {}),
  }));
  const wholeSale = saleDiscount ? { type: saleDiscount.type, value: String(saleDiscount.value) } : null;
  let totals;
  try {
    totals = priceSale(lines, currency, wholeSale);
  } catch (error) {
    if (error instanceof DiscountError) throw new SaleError(error.code, error.message);
    throw error;
  }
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

  const stores = ["meta", "sales", "outbox", "stock_levels", "batch_levels", "customers", "customer_entries", "shifts"];
  return repo.transaction(stores, async () => {
    const customer = customerId ? await repo.get("customers", customerId) : null;
    if (customerId && !customer) {
      throw new SaleError("unknown_customer", "This customer is not on this device.");
    }
    const shiftId = await openShiftId(repo, context);
    const seq = ((await repo.getMeta("device_seq")) ?? 0) + 1;
    const createdAt = new Date(now()).toISOString();
    const eventId = uuidv7();
    const receiptNo = receiptNumber(context, seq);
    const today = businessDate(context.timezone, new Date(now()));
    const atBranch = (store, variantId) =>
      repo.query(store, { index: "[variant_id+branch_id]", equals: [variantId, context.branch_id] });
    for (const line of lines) {
      if (!line.pick) continue;
      const [level] = await atBranch("stock_levels", line.variant_id);
      const plan = planBatches(await atBranch("batch_levels", line.variant_id), {
        quantity: line.quantity,
        today,
        onHand: level?.on_hand ?? null,
        chosen: line.pick.chosen,
      });
      if (plan.blocked) {
        throw new SaleError("expired_batch", `${line.name} has only expired stock. It cannot be sold.`);
      }
      delete line.pick;
      if (plan.parts.length) line.batches = plan.parts;
    }
    const saleTenders = tenders.map((t, i) => ({
      id: uuidv7(),
      ...t,
      change: payment.tender_changes[i],
    }));

    const event = {
      event_id: eventId,
      idempotency_key: eventId,
      type: "sale.completed",
      // v8 (step 6.3) when a tender names a provider payment; v7 (step 4.5) when a manager
      // approved without internet; otherwise v6 as before. v8 allows both.
      // v9 (doc 30) when a line names batches.
      schema: lines.some((l) => l.batches)
        ? 9
        : tenders.some((t) => t.payment_attempt_id)
          ? 8
          : approvals.some((a) => a.offline)
            ? 7
            : 6,
      device_seq: seq,
      device_created_at: createdAt,
      payload: {
        sale: {
          id: saleId,
          register_id: context.register_id,
          seller_membership_id: context.seller_membership_id,
          receipt_no: receiptNo,
          currency,
          lines: lines.map(({ track_stock: _ignored, batches, ...line }) => ({
            ...line,
            ...(batches
              ? { batches: batches.map((b) => ({ batch_id: b.batch_id, quantity: b.quantity })) }
              : {}),
          })),
          tenders: saleTenders,
          totals: { subtotal: totals.subtotal, discount_total: totals.discount_total, total: totals.total },
          ...(wholeSale ? { discount: wholeSale } : {}),
          ...(approvals.length ? { approvals } : {}),
          ...(customerId ? { customer_id: customerId } : {}),
          ...(shiftId ? { shift_id: shiftId } : {}),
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
      lines: lines.map((line, i) => ({
        ...line,
        line_total: totals.line_totals[i],
        line_discount: totals.line_discounts[i],
        sale_discount_share: totals.sale_discount_shares[i],
        net_total: totals.net_line_totals[i],
      })),
      discount_total: totals.discount_total,
      sale_discount: wholeSale ? { ...wholeSale, amount: totals.sale_discount } : null,
      approvals,
      tenders: saleTenders,
      // Step 6.3: the provider that confirmed any verified tender, for the receipt.
      confirmed_by: tenders.some((t) => t.payment_attempt_id) ? (context.payment_gateway?.name ?? null) : null,
      tendered: payment.tendered,
      subtotal: totals.subtotal,
      total: totals.total,
      change: payment.change,
      customer_id: customerId,
      shift_id: shiftId,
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
      for (const part of line.batches ?? []) {
        const rows = await atBranch("batch_levels", line.variant_id);
        const held = rows.find((r) => r.batch_id === part.batch_id);
        await repo.put("batch_levels", { ...held, on_hand: new Big(held.on_hand).minus(part.quantity).toFixed(3) });
      }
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

