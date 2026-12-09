import Big from "big.js";
import { v7 as uuidv7 } from "uuid";

import { formatAmount, parseAmount } from "@/domain/money";
import { PAYMENT_METHODS } from "@/domain/sale";

import { openShiftId } from "../shifts/shifts";
import { validateEvent } from "../sync/events";

/**
 * Expenses recorded on this device (step 3.4, doc 13 §3, D9). Works offline: the expense and
 * its `expense.recorded` outbox event are saved in one local transaction, like a sale.
 * Expenses are never edited; a mistake is corrected later (Phase 4).
 */

export class ExpenseError extends Error {
  constructor(code, message) {
    super(message);
    this.name = "ExpenseError";
    this.code = code;
  }
}

export const NOTE_MAX = 200;
const REFERENCE_MAX = 100;

/** Active expense categories in the owner's order (pulled from the server). */
export async function activeExpenseCategories(repo) {
  const rows = await repo.query("expense_categories");
  return rows
    .filter((c) => c.is_active !== false)
    .sort((a, b) => a.sort_order - b.sort_order || a.name.localeCompare(b.name));
}

/**
 * @param {{ repo: import("../repo").LocalRepository, context: object, amount: string,
 *   method?: string, categoryId?: string|null, note?: string, reference?: string,
 *   now?: () => number }} args
 * @returns {Promise<object>} the local expense record
 */
export async function recordExpense({
  repo,
  context,
  amount,
  method = "cash",
  categoryId = null,
  note = "",
  reference = "",
  now = Date.now,
}) {
  if (!context?.seller_membership_id) throw new ExpenseError("not_signed_in", "Sign in again first.");
  if (!PAYMENT_METHODS.includes(method)) {
    throw new ExpenseError("invalid_method", `Unknown payment method "${method}".`);
  }
  const currency = context.currency;
  const value = parseAmount(amount, currency);
  if (value === null || new Big(value).lte(0)) {
    throw new ExpenseError("invalid_amount", `"${amount}" is not a valid amount.`);
  }
  const cleanNote = String(note ?? "").trim().replace(/\s+/g, " ");
  if (cleanNote.length > NOTE_MAX) {
    throw new ExpenseError("invalid_note", `The note is longer than ${NOTE_MAX} characters.`);
  }
  const ref = method === "cash" ? "" : String(reference ?? "").trim();
  if (ref.length > REFERENCE_MAX) {
    throw new ExpenseError("invalid_reference", `The reference is longer than ${REFERENCE_MAX} characters.`);
  }

  return repo.transaction(["meta", "expenses", "expense_categories", "outbox", "shifts"], async () => {
    const category = categoryId ? await repo.get("expense_categories", categoryId) : null;
    if (categoryId && !category) {
      throw new ExpenseError("unknown_category", "This category is not on this device.");
    }
    const shiftId = await openShiftId(repo, context);
    const seq = ((await repo.getMeta("device_seq")) ?? 0) + 1;
    const createdAt = new Date(now()).toISOString();
    const id = uuidv7();
    const eventId = uuidv7();
    const event = {
      event_id: eventId,
      idempotency_key: eventId,
      type: "expense.recorded",
      schema: 2,
      device_seq: seq,
      device_created_at: createdAt,
      payload: {
        expense: {
          id,
          register_id: context.register_id ?? null,
          category_id: categoryId,
          currency,
          method,
          amount: value,
          ...(ref ? { reference: ref } : {}),
          ...(cleanNote ? { note: cleanNote } : {}),
          ...(shiftId ? { shift_id: shiftId } : {}),
          recorded_by_membership_id: context.seller_membership_id,
        },
      },
    };
    const check = validateEvent(event);
    if (!check.valid) throw new ExpenseError("invalid_event", `Could not be saved: ${check.error}`);

    const record = {
      id,
      created_at: createdAt,
      amount: formatAmount(value, currency),
      currency,
      method,
      reference: ref || null,
      note: cleanNote || null,
      category_id: categoryId,
      shift_id: shiftId,
      category_name: category?.name ?? null,
      branch_id: context.branch_id ?? null,
      recorded_by_membership_id: context.seller_membership_id,
      sync_status: "pending", // pending → synced | needs_attention
      conflicts: [],
      event_id: eventId,
    };
    await repo.setMeta("device_seq", seq);
    await repo.put("expenses", record);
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
    return record;
  });
}

/** Expenses recorded on this device with `from <= created_at < to` (ISO strings), newest first. */
export async function expensesBetween(repo, from, to) {
  const rows = await repo.query("expenses");
  return rows
    .filter((e) => e.created_at >= from && e.created_at < to)
    .sort((a, b) => (a.created_at < b.created_at ? 1 : -1));
}

/** Count, total and totals by method. Expenses the server rejected are left out. */
export function expenseTotals(expenses, currency) {
  const counted = expenses.filter((e) => e.sync_status !== "needs_attention");
  const byMethod = {};
  let total = new Big(0);
  for (const e of counted) {
    total = total.plus(e.amount);
    byMethod[e.method] = new Big(byMethod[e.method] ?? 0).plus(e.amount);
  }
  return {
    count: counted.length,
    total: formatAmount(total, currency),
    by_method: Object.fromEntries(
      Object.entries(byMethod).map(([method, sum]) => [method, formatAmount(sum, currency)]),
    ),
  };
}

