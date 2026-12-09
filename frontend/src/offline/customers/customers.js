import Big from "big.js";
import { v7 as uuidv7 } from "uuid";

import { formatAmount, parseAmount } from "@/domain/money";
import { PAYMENT_METHODS } from "@/domain/sale";

import { openShiftId } from "../shifts/shifts";
import { validateEvent } from "../sync/events";

/**
 * Customers and what they owe, on this device (step 3.3, doc 13 §4).
 *
 * The server keeps each customer's ledger and balance. The device holds:
 * - `customers`: customers pulled from the server (with their balance at that moment), plus
 *   customers created here that have not reached the server yet (`local: true`);
 * - `customer_entries`: credit sales and payments made ON THIS DEVICE.
 *
 * Balance shown = pulled balance + this device's entries the pulled balance does not include
 * yet. An entry is included once the server has applied it (`customer_version` from the push
 * result) AND the pulled customer is at least that version. Entries the server rejected are
 * never counted.
 *
 * Every write here is one local transaction with its outbox event, like a sale.
 */

export class CustomerError extends Error {
  constructor(code, message) {
    super(message);
    this.name = "CustomerError";
    this.code = code;
  }
}

export const NAME_MAX = 120;
const REFERENCE_MAX = 100;
const PHONE = /^\+?\d{3,20}$/;

/** Mirrors the server: drop spaces, dashes, dots and brackets; "" means no phone. */
export function normalisePhone(value) {
  const text = String(value ?? "").replace(/[\s\-.()]/g, "");
  if (!text) return null;
  if (!PHONE.test(text)) {
    throw new CustomerError("invalid_phone", "The phone number must be digits (a leading + is allowed).");
  }
  return text;
}

function phoneDigits(value) {
  return String(value ?? "").replace(/\D/g, "");
}

async function nextSeq(repo) {
  const seq = ((await repo.getMeta("device_seq")) ?? 0) + 1;
  await repo.setMeta("device_seq", seq);
  return seq;
}

function outboxRow(event) {
  return {
    event_id: event.event_id,
    idempotency_key: event.idempotency_key,
    device_seq: event.device_seq,
    created_at: event.device_created_at,
    state: "pending",
    attempts: 0,
    next_attempt_at: 0,
    last_error: null,
    result: null,
    event,
  };
}

function checkEvent(event) {
  const check = validateEvent(event);
  if (!check.valid) throw new CustomerError("invalid_event", `Could not be saved: ${check.error}`);
}

/** Customers with the same phone number (any format), for the "possible duplicate" hint. */
export async function customersWithPhone(repo, phone) {
  const digits = phoneDigits(phone);
  if (!digits) return [];
  const all = await repo.query("customers");
  return all.filter((c) => c.phone && phoneDigits(c.phone) === digits);
}

/**
 * Add a customer on this device; works offline. A phone number another customer already has
 * is allowed (two people can share a phone); the caller shows `duplicates` as a hint and the
 * server flags it for a manager.
 * @returns {Promise<{customer: object, duplicates: object[]}>}
 */
export async function createCustomer({ repo, context, name, phone, creditLimit, now = Date.now }) {
  const cleanName = String(name ?? "").trim().replace(/\s+/g, " ");
  if (!cleanName) throw new CustomerError("invalid_name", "Enter the customer's name.");
  if (cleanName.length > NAME_MAX) {
    throw new CustomerError("invalid_name", `The name is longer than ${NAME_MAX} characters.`);
  }
  const cleanPhone = normalisePhone(phone);
  let limit = null;
  if (String(creditLimit ?? "").trim() !== "") {
    limit = parseAmount(creditLimit, context.currency);
    if (limit === null) throw new CustomerError("invalid_credit_limit", `"${creditLimit}" is not a valid amount.`);
  }
  const duplicates = await customersWithPhone(repo, cleanPhone);

  const customer = await repo.transaction(["meta", "customers", "outbox"], async () => {
    const seq = await nextSeq(repo);
    const createdAt = new Date(now()).toISOString();
    const id = uuidv7();
    const eventId = uuidv7();
    const event = {
      event_id: eventId,
      idempotency_key: eventId,
      type: "customer.created",
      schema: 1,
      device_seq: seq,
      device_created_at: createdAt,
      payload: { customer: { id, name: cleanName, phone: cleanPhone, credit_limit: limit } },
    };
    checkEvent(event);
    const record = {
      id,
      name: cleanName,
      phone: cleanPhone,
      credit_limit: limit,
      is_active: true,
      balance: formatAmount("0", context.currency),
      server_version: 0,
      details_version: 1,
      local: true, // not on the server yet
      sync_status: "pending",
      event_id: eventId,
      created_at: createdAt,
    };
    await repo.put("customers", record);
    await repo.put("outbox", outboxRow(event));
    return record;
  });
  return { customer, duplicates };
}

/**
 * The entry a credit sale adds to the customer's account. Called inside the sale's own
 * transaction (record-sale.js), so the sale and the debt are saved together.
 */
export function creditSaleEntry({ sale, customerId, amount, eventId }) {
  return {
    id: uuidv7(),
    customer_id: customerId,
    kind: "credit_sale",
    amount, // positive: the customer owes more
    currency: sale.currency,
    sale_id: sale.id,
    receipt_no: sale.receipt_no,
    method: "credit",
    event_id: eventId,
    created_at: sale.created_at,
    sync_status: "pending",
    customer_version: null,
  };
}

function paymentReceiptNo(context, seq) {
  const device = context.device_id.replace(/-/g, "").slice(-4).toUpperCase();
  const where = context.register_code ? `${context.branch_code}-${context.register_code}` : "PAY";
  return `${where}-${device}-P${String(seq).padStart(6, "0")}`;
}

/**
 * Record money a customer paid towards their debt; works offline. Paying more than owed is
 * allowed (the extra is held as credit for them; the server flags it).
 * @returns {Promise<object>} the local entry
 */
export async function recordPayment({ repo, context, customerId, method, amount, reference, now = Date.now }) {
  if (!context?.seller_membership_id) throw new CustomerError("not_signed_in", "Sign in again first.");
  if (!PAYMENT_METHODS.includes(method)) {
    throw new CustomerError("invalid_method", `Unknown payment method "${method}".`);
  }
  const currency = context.currency;
  const value = parseAmount(amount, currency);
  if (value === null || new Big(value).lte(0)) {
    throw new CustomerError("invalid_amount", `"${amount}" is not a valid amount.`);
  }
  const ref = String(reference ?? "").trim();
  if (ref.length > REFERENCE_MAX) {
    throw new CustomerError("invalid_reference", `The reference is longer than ${REFERENCE_MAX} characters.`);
  }

  return repo.transaction(["meta", "customers", "customer_entries", "outbox", "shifts"], async () => {
    const customer = await repo.get("customers", customerId);
    if (!customer) throw new CustomerError("unknown_customer", "This customer is not on this device.");
    const shiftId = await openShiftId(repo, context);
    const seq = await nextSeq(repo);
    const createdAt = new Date(now()).toISOString();
    const paymentId = uuidv7();
    const eventId = uuidv7();
    const receiptNo = paymentReceiptNo(context, seq);
    const event = {
      event_id: eventId,
      idempotency_key: eventId,
      type: "customer.payment_recorded",
      schema: 2,
      device_seq: seq,
      device_created_at: createdAt,
      payload: {
        payment: {
          id: paymentId,
          customer_id: customerId,
          register_id: context.register_id ?? null,
          receipt_no: receiptNo,
          currency,
          method,
          amount: value,
          ...(method !== "cash" && ref ? { reference: ref } : {}),
          ...(shiftId ? { shift_id: shiftId } : {}),
          recorded_by_membership_id: context.seller_membership_id,
        },
      },
    };
    checkEvent(event);
    const entry = {
      id: paymentId,
      customer_id: customerId,
      kind: "payment",
      amount: new Big(value).times(-1).toFixed(), // negative: the customer owes less
      currency,
      receipt_no: receiptNo,
      method,
      reference: method !== "cash" && ref ? ref : null,
      shift_id: shiftId,
      event_id: eventId,
      created_at: createdAt,
      sync_status: "pending",
      customer_version: null,
    };
    await repo.put("customer_entries", entry);
    await repo.put("outbox", outboxRow(event));
    return entry;
  });
}

/** Is this entry already part of the customer's pulled balance? */
function reflected(entry, customer) {
  return entry.customer_version != null && (customer.server_version ?? 0) >= entry.customer_version;
}

/** Entries from this device still to be added to the pulled balance (newest first). */
export function unreflectedEntries(customer, entries) {
  return entries
    .filter((e) => e.sync_status !== "needs_attention" && !reflected(e, customer))
    .sort((a, b) => (a.created_at < b.created_at ? 1 : -1));
}

/** What the customer owes now, as far as this device knows. Negative = in credit. */
export function displayBalance(customer, entries = []) {
  const extra = unreflectedEntries(customer, entries).reduce((sum, e) => sum.plus(e.amount), new Big(0));
  return extra.plus(customer.balance ?? "0").toFixed(4);
}

/**
 * Would adding `amount` take the customer over their credit limit? A warning only: credit is
 * never blocked (doc 13 D4). Returns null when there is no limit or it is not exceeded.
 */
export function creditLimitWarning(customer, balance, amount) {
  if (customer?.credit_limit == null) return null;
  const after = new Big(balance ?? "0").plus(amount ?? "0");
  if (after.lte(customer.credit_limit)) return null;
  return { limit: customer.credit_limit, after: after.toFixed(4) };
}

export async function entriesFor(repo, customerId) {
  return repo.query("customer_entries", { index: "customer_id", equals: customerId });
}

/** One customer with `owed` (the balance this device shows) and its local entries. */
export async function getCustomer(repo, id) {
  const customer = await repo.get("customers", id);
  if (!customer) return null;
  const entries = await entriesFor(repo, id);
  return { ...customer, owed: displayBalance(customer, entries), entries };
}

/**
 * Customers for lists and pickers, by name. `search` matches the name, or the phone digits.
 * `owing` keeps only customers who owe something. `active` (default true) hides archived ones.
 */
export async function listCustomers(repo, { search = "", owing = false, active = true } = {}) {
  const [customers, entries] = await Promise.all([repo.query("customers"), repo.query("customer_entries")]);
  const byCustomer = new Map();
  for (const e of entries) {
    if (!byCustomer.has(e.customer_id)) byCustomer.set(e.customer_id, []);
    byCustomer.get(e.customer_id).push(e);
  }
  const term = search.trim().toLowerCase();
  const digits = phoneDigits(term);
  return customers
    .filter((c) => !active || c.is_active !== false)
    .filter(
      (c) =>
        !term ||
        c.name.toLowerCase().includes(term) ||
        (digits.length >= 3 && phoneDigits(c.phone).includes(digits)),
    )
    .map((c) => ({ ...c, owed: displayBalance(c, byCustomer.get(c.id) ?? []) }))
    .filter((c) => !owing || new Big(c.owed).gt(0))
    .sort((a, b) => a.name.localeCompare(b.name));
}

/** Total owed to the business by the customers given (customers in credit count as 0). */
export function totalOwed(customers) {
  return customers
    .reduce((sum, c) => (new Big(c.owed).gt(0) ? sum.plus(c.owed) : sum), new Big(0))
    .toFixed(4);
}
