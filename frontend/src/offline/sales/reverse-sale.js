import Big from "big.js";
import { v7 as uuidv7 } from "uuid";

import { formatAmount, parseAmount } from "@/domain/money";
import { paidByMethod, refundCheck, returnAmounts, ReturnError } from "@/domain/reversal";
import { TENDER_METHODS } from "@/domain/sale";

import { openShiftId } from "../shifts/shifts";
import { validateEvent } from "../sync/events";
import { businessDate } from "./batches";
import { receiptNumber } from "./record-sale";

/**
 * Voids and returns on this device (step 4.4, doc 16 §4.3, D6, D7).
 *
 * A void undoes a whole sale; a return takes back some items, each back on the shelf or
 * written off. Neither changes the sale: a new record points to it. Like a sale, ONE local
 * transaction saves the record, its outbox event, the next device sequence number, the
 * stock put back and, for a credit sale, the amount taken off the customer's debt.
 *
 * Offline, the till can only reverse sales it knows (D7): its own, or one it looked up
 * online. It refuses to return more than is left or refund more than was paid, as far as it
 * knows; the server checks again and flags what two tills did between them.
 */

export class ReversalError extends Error {
  constructor(code, message) {
    super(message);
    this.name = "ReversalError";
    this.code = code;
  }
}

export const REASON_MAX = 200;
export const REFERENCE_MAX = 100;

/** Voids and returns of a sale recorded on this device, oldest first. */
export async function reversalsOf(repo, saleId) {
  const rows = await repo.query("reversals", { index: "sale_id", equals: saleId });
  return rows.sort((a, b) => (a.created_at < b.created_at ? -1 : 1));
}

function add(map, key, value) {
  map[key] = new Big(map[key] ?? 0).plus(value).toFixed();
}

/**
 * A sale as the void and return screens use it, from this device's record or the server's
 * (looked up online), with what has come back already. Local reversals not yet on the
 * server are added to the server's figures.
 *
 * @param {object} sale  a local sale record, or a sale from GET /api/v1/sales
 * @param {{ local?: object[], fromServer?: boolean }} options
 */
export function returnableSale(sale, { local = [], fromServer = false } = {}) {
  const returned = {};
  const refunded = {};
  const serverIds = new Set();
  if (fromServer) {
    for (const r of sale.reversals ?? []) {
      serverIds.add(r.id);
      for (const f of r.refunds) add(refunded, f.method, f.amount);
    }
    for (const line of sale.lines) add(returned, line.id, line.returned_quantity ?? "0");
  }
  for (const r of local) {
    if (serverIds.has(r.id)) continue;
    for (const line of r.lines) add(returned, line.sale_line_id, line.quantity);
    for (const f of r.refunds) add(refunded, f.method, f.amount);
  }
  const lines = sale.lines.map((line) => ({
    id: line.id,
    name: line.product_name ?? line.name,
    variant_id: line.variant ?? line.variant_id,
    quantity: line.quantity,
    net_total: line.net_total ?? line.line_total,
    track_stock: line.track_stock ?? true,
    batches: line.batches ?? [], // only a sale made on this till knows them
    returned: new Big(returned[line.id] ?? 0).toFixed(),
  }));
  const tenders = (sale.tenders?.length ? sale.tenders : [{ method: "cash", amount: sale.tendered, change: sale.change }])
    .map((t) => ({
      method: t.method,
      amount: t.amount,
      change: t.change ?? "0",
      // Step 6.4: paid through the provider, so it can go back the same way.
      ...(t.payment_attempt_id ? { payment_attempt_id: t.payment_attempt_id } : {}),
    }));
  return {
    id: sale.id,
    receipt_no: sale.receipt_no,
    currency: sale.currency,
    created_at: sale.created_at ?? sale.device_created_at,
    total: sale.total,
    seller_membership_id: sale.seller_membership_id ?? sale.membership ?? null,
    customer_id: sale.customer_id ?? null,
    customer_name: sale.customer_name ?? null,
    lines,
    tenders,
    paid: paidByMethod(tenders, sale.currency),
    refunded,
    nothing_returned: lines.every((l) => new Big(l.returned).eq(0)),
    fully_returned: lines.every((l) => new Big(l.returned).gte(l.quantity)),
    from_server: fromServer,
  };
}

/** Quantity of a line still to come back. */
export function leftOf(line) {
  const left = new Big(line.quantity).minus(line.returned);
  return left.gt(0) ? left.toFixed() : "0";
}

/** What the chosen items are worth: {line_amounts, refund_total}. Items: [{line_id, quantity}]. */
export function worthOf(sale, items) {
  const index = new Map(sale.lines.map((l, i) => [l.id, i]));
  return returnAmounts(
    sale.lines.map((l) => ({ quantity: l.quantity, net_total: l.net_total })),
    sale.lines.map((l) => l.returned),
    items.map((item) => ({ line: index.get(item.line_id) ?? -1, quantity: item.quantity })),
    sale.currency,
  );
}

/** What is left to refund per method and in total. */
export function refundableOf(sale) {
  return refundCheck(sale.paid, sale.refunded, [], sale.currency).remaining;
}

/** Minutes since the person signed in now made this sale themselves, else null (D4 grace). */
export function ownMinutesAgo(sale, membershipId, now = Date.now()) {
  if (!sale.seller_membership_id || sale.seller_membership_id !== membershipId) return null;
  return Math.max(now - new Date(sale.created_at).getTime(), 0) / 60_000;
}

const PROVIDER_METHODS = ["momo", "card"];

/**
 * The payment the provider confirmed for this sale by `method`, if any (step 6.4): a refund
 * that way can go back through the provider instead of being sent by hand.
 */
export function providerPaymentFor(sale, method) {
  if (!PROVIDER_METHODS.includes(method)) return null;
  return sale.tenders.find((t) => t.method === method && t.payment_attempt_id) ?? null;
}

function normaliseRefunds(refunds, currency) {
  return (refunds ?? [])
    .filter((r) => String(r?.amount ?? "").trim() !== "")
    .map((r) => {
      if (!TENDER_METHODS.includes(r.method)) {
        throw new ReversalError("invalid_method", `Unknown refund method "${r.method}".`);
      }
      const amount = parseAmount(r.amount, currency);
      if (amount === null || new Big(amount).lte(0)) {
        throw new ReversalError("invalid_amount", `"${r.amount}" is not a valid amount.`);
      }
      const reference = String(r.reference ?? "").trim();
      if (reference.length > REFERENCE_MAX) {
        throw new ReversalError("invalid_reference", `The reference is longer than ${REFERENCE_MAX} characters.`);
      }
      const recorded = r.method !== "cash" && r.method !== "credit";
      const through = r.payment_attempt_id && PROVIDER_METHODS.includes(r.method) ? r.payment_attempt_id : null;
      return {
        method: r.method,
        amount,
        ...(recorded && reference && !through ? { reference } : {}),
        ...(through ? { payment_attempt_id: through } : {}),
      };
    })
    .filter((r) => new Big(r.amount).gt(0));
}

/**
 * Record a void or a return.
 *
 * @param {{ repo: import("../repo").LocalRepository, context: object, sale: object,
 *   kind: "void"|"return", items?: {line_id: string, quantity: string, restock?: boolean}[],
 *   refunds: {method: string, amount: string, reference?: string}[], reason: string,
 *   approvals?: object[], now?: () => number, id?: string }} args
 *   `id` is made first when a manager approves without internet: the signature names it.
 *   `sale` comes from returnableSale. A void takes everything back to the shelf.
 * @returns {Promise<object>} the saved local reversal record
 */
export async function recordReversal({
  repo, context, sale, kind, items = [], refunds, reason, approvals = [], now = Date.now, id = uuidv7(),
}) {
  if (!context?.register_id) throw new ReversalError("no_register", "This device is not set up as a till.");
  if (!context.seller_membership_id) throw new ReversalError("not_signed_in", "Sign in again first.");
  const currency = sale.currency;
  const why = String(reason ?? "").trim().replace(/\s+/g, " ");
  if (!why) throw new ReversalError("reason_required", "Say why (for example: rang up by mistake).");
  if (why.length > REASON_MAX) throw new ReversalError("invalid_reason", `The reason is longer than ${REASON_MAX} characters.`);

  let chosen;
  if (kind === "void") {
    if (!sale.nothing_returned) {
      throw new ReversalError("already_returned", "Some items were already returned. Use Return items for the rest.");
    }
    chosen = sale.lines.map((l) => ({ line_id: l.id, quantity: l.quantity, restock: true }));
  } else {
    chosen = items
      .filter((i) => String(i.quantity ?? "").trim() !== "" && new Big(i.quantity || 0).gt(0))
      .map((i) => ({ line_id: i.line_id, quantity: new Big(i.quantity).toFixed(), restock: i.restock !== false }));
    if (!chosen.length) throw new ReversalError("nothing_returned", "Choose what comes back.");
    for (const item of chosen) {
      const line = sale.lines.find((l) => l.id === item.line_id);
      if (!line) throw new ReversalError("invalid_return", "That item is not on this receipt.");
      if (new Big(item.quantity).gt(leftOf(line))) {
        throw new ReversalError("over_return", `Only ${leftOf(line)} of ${line.name} is left to return.`);
      }
    }
  }
  let worth;
  try {
    worth = worthOf(sale, chosen);
  } catch (error) {
    if (error instanceof ReturnError) throw new ReversalError(error.code, error.message);
    throw error;
  }
  const money = normaliseRefunds(refunds, currency);
  const given = money.reduce((sum, r) => sum.plus(r.amount), new Big(0));
  if (!given.eq(worth.refund_total)) {
    throw new ReversalError(
      "refund_mismatch",
      `The refunds add up to ${formatAmount(given, currency)}, not ${worth.refund_total}.`,
    );
  }
  const checked = refundCheck(sale.paid, sale.refunded, money, currency);
  if (checked.over.length) {
    throw new ReversalError("over_refund", "That is more than was paid that way. Refund in cash or the way it was paid.");
  }
  if (money.some((r) => r.method === "credit") && !sale.customer_id) {
    throw new ReversalError("invalid_refund", "Only a sale to a customer can take a refund off their debt.");
  }

  const type = kind === "void" ? "sale.voided" : "sale.returned";
  const key = kind === "void" ? "void" : "return";
  const stores = ["meta", "reversals", "outbox", "stock_levels", "batch_levels", "customer_entries", "shifts"];
  return repo.transaction(stores, async () => {
    const shiftId = await openShiftId(repo, context);
    const seq = ((await repo.getMeta("device_seq")) ?? 0) + 1;
    const createdAt = new Date(now()).toISOString();
    const eventId = uuidv7();
    const receiptNo = receiptNumber(context, seq);
    const lines = chosen.map((item, i) => ({ id: uuidv7(), ...item, amount: worth.line_amounts[i] }));
    const refundRows = money.map((r) => ({ id: uuidv7(), ...r }));
    const data = {
      id,
      sale_id: sale.id,
      register_id: context.register_id,
      receipt_no: receiptNo,
      currency,
      reason: why,
      recorded_by_membership_id: context.seller_membership_id,
      ...(kind === "return"
        ? {
            lines: lines.map((l) => ({
              id: l.id, sale_line_id: l.line_id, quantity: l.quantity, restock: l.restock,
            })),
          }
        : {}),
      refunds: refundRows,
      totals: { refund_total: worth.refund_total },
      ...(approvals.length ? { approvals } : {}),
      ...(shiftId ? { shift_id: shiftId } : {}),
    };
    const event = {
      event_id: eventId,
      idempotency_key: eventId,
      type,
      // v3: a refund goes back through the provider (6.4); v2: approved without internet (4.5)
      schema: refundRows.some((r) => r.payment_attempt_id) ? 3 : approvals.some((a) => a.offline) ? 2 : 1,
      device_seq: seq,
      device_created_at: createdAt,
      payload: { [key]: data },
    };
    const check = validateEvent(event);
    if (!check.valid) throw new ReversalError("invalid_event", `Could not be saved: ${check.error}`);

    const byId = new Map(sale.lines.map((l) => [l.id, l]));
    const record = {
      id,
      kind,
      sale_id: sale.id,
      sale_receipt_no: sale.receipt_no,
      receipt_no: receiptNo,
      device_seq: seq,
      created_at: createdAt,
      register_id: context.register_id,
      branch_id: context.branch_id ?? null,
      shift_id: shiftId,
      currency,
      reason: why,
      recorded_by_membership_id: context.seller_membership_id,
      recorded_by_name: context.user_name ?? null,
      lines: lines.map((l) => ({
        id: l.id,
        sale_line_id: l.line_id,
        name: byId.get(l.line_id).name,
        variant_id: byId.get(l.line_id).variant_id,
        quantity: l.quantity,
        amount: l.amount,
        restock: l.restock,
      })),
      refunds: refundRows,
      refund_total: worth.refund_total,
      provider_name: refundRows.some((r) => r.payment_attempt_id) ? (context.payment_gateway?.name ?? null) : null,
      customer_id: sale.customer_id,
      customer_name: sale.customer_name,
      approvals,
      sync_status: "pending",
      conflicts: [],
      event_id: eventId,
    };

    await repo.setMeta("device_seq", seq);
    await repo.put("reversals", record);
    await repo.put("outbox", {
      event_id: eventId,
      idempotency_key: eventId,
      device_seq: seq,
      created_at: createdAt,
      state: "pending",
      attempts: 0,
      next_attempt_at: 0,
      last_error: null,
      result: null,
      event,
    });
    const credit = refundRows.filter((r) => r.method === "credit").reduce((s, r) => s.plus(r.amount), new Big(0));
    if (credit.gt(0)) {
      await repo.put("customer_entries", {
        id: uuidv7(),
        customer_id: sale.customer_id,
        kind: "refund",
        amount: formatAmount(credit.neg(), currency), // negative: owes less
        currency,
        sale_id: sale.id,
        receipt_no: receiptNo,
        method: "credit",
        event_id: eventId,
        created_at: createdAt,
        sync_status: "pending",
        customer_version: null,
      });
    }
    // Show the stock the till will have once the server applies this; the next pull
    // replaces it with the server's figure.
    for (const line of record.lines) {
      const sold = byId.get(line.sale_line_id);
      if (!line.restock || sold.track_stock === false) continue;
      // Back into the batches it came from, latest first. Expired goods are written off.
      let back = new Big(line.quantity);
      let expired = new Big(0);
      const today = businessDate(context.timezone, new Date(now()));
      let already = new Big(sold.returned ?? 0); // earlier returns filled the latest first
      for (const part of [...(sold.batches ?? [])].reverse()) {
        const used = already.lt(part.quantity) ? already : new Big(part.quantity);
        already = already.minus(used);
        const room = new Big(part.quantity).minus(used);
        const amount = back.lt(room) ? back : room;
        if (amount.lte(0)) continue;
        back = back.minus(amount);
        if (part.expiry_date < today) {
          expired = expired.plus(amount);
          continue;
        }
        const rows = await repo.query("batch_levels", {
          index: "[variant_id+branch_id]",
          equals: [line.variant_id, context.branch_id],
        });
        const held = rows.find((r) => r.batch_id === part.batch_id);
        if (held) {
          await repo.put("batch_levels", { ...held, on_hand: new Big(held.on_hand).plus(amount).toFixed(3) });
        }
      }
      const [level] = await repo.query("stock_levels", {
        index: "[variant_id+branch_id]",
        equals: [line.variant_id, context.branch_id],
      });
      if (level) {
        await repo.put("stock_levels", { ...level, on_hand: new Big(level.on_hand).plus(line.quantity).minus(expired).toFixed(3) });
      }
    }
    return record;
  });
}
