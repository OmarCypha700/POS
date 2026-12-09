import Big from "big.js";
import { v7 as uuidv7 } from "uuid";

import { formatAmount, parseAmount } from "@/domain/money";
import { cashDifference, expectedCash, MOVEMENT_KINDS } from "@/domain/shift";

import { validateEvent } from "../sync/events";

/**
 * Till shifts on this device (step 4.1, doc 16 D3). Open with a counted float, record cash
 * paid in, paid out and dropped to the safe, and close with a count. Works offline: each
 * step is saved with its outbox event in one local transaction, like a sale.
 *
 * Sales, debt payments and expenses recorded while a shift is open carry its id
 * (`openShiftId`), so the till and the server work out the same expected cash
 * (contracts/test-vectors/shift-cash.json). The server's figure wins when they differ.
 */

export class ShiftError extends Error {
  constructor(code, message) {
    super(message);
    this.name = "ShiftError";
    this.code = code;
  }
}

export const REASON_MAX = 200;
export const SHIFT_STORES = ["shifts", "cash_movements"];

function clean(text) {
  return String(text ?? "").trim().replace(/\s+/g, " ");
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

async function nextSeq(repo) {
  const seq = ((await repo.getMeta("device_seq")) ?? 0) + 1;
  await repo.setMeta("device_seq", seq);
  return seq;
}

function envelope(type, seq, createdAt, payload) {
  const eventId = uuidv7();
  const event = {
    event_id: eventId,
    idempotency_key: eventId,
    type,
    schema: 1,
    device_seq: seq,
    device_created_at: createdAt,
    payload,
  };
  const check = validateEvent(event);
  if (!check.valid) throw new ShiftError("invalid_event", `Could not be saved: ${check.error}`);
  return event;
}

function money(value, currency, { allowZero = true } = {}) {
  const parsed = parseAmount(value, currency);
  if (parsed === null || (!allowZero && new Big(parsed).lte(0))) {
    throw new ShiftError("invalid_amount", `"${value}" is not a valid amount.`);
  }
  return parsed;
}

/** The shift open on this till, or null. Call inside a transaction that includes "shifts". */
export async function currentShift(repo, registerId) {
  if (!registerId) return null;
  const open = await repo.query("shifts", { index: "status", equals: "open" });
  return (
    open
      .filter((s) => s.register_id === registerId)
      .sort((a, b) => (a.opened_at < b.opened_at ? 1 : -1))[0] ?? null
  );
}

/** For sales, payments and expenses: the id of the shift open on this till, or null. */
export async function openShiftId(repo, context) {
  return (await currentShift(repo, context?.register_id))?.id ?? null;
}

function requireTill(context) {
  if (!context?.register_id) throw new ShiftError("no_register", "This device is not set up as a till.");
  if (!context.seller_membership_id) throw new ShiftError("not_signed_in", "Sign in again first.");
}

/** Open a shift on this till with the float counted into the drawer. */
export async function openShift({ repo, context, openingFloat, now = Date.now }) {
  requireTill(context);
  const currency = context.currency;
  const float = money(openingFloat, currency);
  return repo.transaction(["meta", "shifts", "outbox"], async () => {
    if (await currentShift(repo, context.register_id)) {
      throw new ShiftError("shift_open", "A shift is already open on this till. Close it first.");
    }
    const seq = await nextSeq(repo);
    const createdAt = new Date(now()).toISOString();
    const id = uuidv7();
    const event = envelope("shift.opened", seq, createdAt, {
      shift: {
        id,
        register_id: context.register_id,
        currency,
        opening_float: float,
        opened_by_membership_id: context.seller_membership_id,
      },
    });
    const shift = {
      id,
      register_id: context.register_id,
      branch_id: context.branch_id ?? null,
      currency,
      status: "open",
      opening_float: formatAmount(float, currency),
      opened_at: createdAt,
      opened_by_membership_id: context.seller_membership_id,
      opened_by_name: context.seller_name ?? null,
      open_event_id: event.event_id,
      sync_status: "pending", // pending → synced | needs_attention (for the open)
      conflicts: [],
    };
    await repo.put("shifts", shift);
    await repo.put("outbox", outboxRow(event));
    return shift;
  });
}

/** Cash paid in, paid out or dropped to the safe during the open shift. */
export async function recordCashMovement({ repo, context, kind, amount, reason = "", now = Date.now }) {
  requireTill(context);
  if (!MOVEMENT_KINDS.includes(kind)) throw new ShiftError("invalid_kind", `Unknown kind "${kind}".`);
  const currency = context.currency;
  const value = money(amount, currency, { allowZero: false });
  const why = clean(reason);
  if (why.length > REASON_MAX) {
    throw new ShiftError("invalid_reason", `The reason is longer than ${REASON_MAX} characters.`);
  }
  if (kind !== "drop" && !why) {
    throw new ShiftError("reason_required", "Say what the cash was for.");
  }
  return repo.transaction(["meta", "shifts", "cash_movements", "outbox"], async () => {
    const shift = await currentShift(repo, context.register_id);
    if (!shift) throw new ShiftError("no_shift", "Open a shift first.");
    const seq = await nextSeq(repo);
    const createdAt = new Date(now()).toISOString();
    const id = uuidv7();
    const event = envelope("cash.movement_recorded", seq, createdAt, {
      movement: {
        id,
        shift_id: shift.id,
        kind,
        currency,
        amount: value,
        ...(why ? { reason: why } : {}),
        recorded_by_membership_id: context.seller_membership_id,
      },
    });
    const movement = {
      id,
      shift_id: shift.id,
      kind,
      amount: formatAmount(value, currency),
      currency,
      reason: why || null,
      created_at: createdAt,
      recorded_by_membership_id: context.seller_membership_id,
      event_id: event.event_id,
      sync_status: "pending",
    };
    await repo.put("cash_movements", movement);
    await repo.put("outbox", outboxRow(event));
    return movement;
  });
}

export const DRAWER_REASONS = ["cash_sale", "no_sale"];

/**
 * The cash drawer was opened (step 7.5, ADR-054). Called only after the desktop app
 * reports the pulse was sent, so the record says what happened. Saved as an outbox event
 * only: managers see openings on the shift and in the audit log once the server has it.
 * A "no_sale" opening is checked against cash_management.drawer.open on the server; one it
 * would not have allowed is kept and flagged, never dropped.
 */
export async function recordDrawerOpening({ repo, context, reason, saleId = null, note = "", now = Date.now }) {
  requireTill(context);
  if (!DRAWER_REASONS.includes(reason)) throw new ShiftError("invalid_reason", `Unknown reason "${reason}".`);
  const why = clean(note);
  if (why.length > REASON_MAX) {
    throw new ShiftError("invalid_reason", `The note is longer than ${REASON_MAX} characters.`);
  }
  return repo.transaction(["meta", "shifts", "outbox"], async () => {
    const shift = await currentShift(repo, context.register_id);
    const seq = await nextSeq(repo);
    const createdAt = new Date(now()).toISOString();
    const opening = {
      id: uuidv7(),
      register_id: context.register_id,
      reason,
      opened_by_membership_id: context.seller_membership_id,
      ...(shift ? { shift_id: shift.id } : {}),
      ...(saleId ? { sale_id: saleId } : {}),
      ...(why ? { note: why } : {}),
    };
    const event = envelope("drawer.opened", seq, createdAt, { opening });
    await repo.put("outbox", outboxRow(event));
    return { ...opening, opened_at: createdAt, event_id: event.event_id };
  });
}

/** Records the server refused are not part of the shift: it never saw them. */
const counts = (record) => record.sync_status !== "needs_attention";

/**
 * The till's figures for a shift, from what was recorded on this device. Same keys as the
 * server's (apps/cash_management/calc.py), plus the movements themselves.
 */
export async function shiftFigures(repo, shift) {
  const [sales, entries, expenses, movements, reversals] = await Promise.all([
    repo.query("sales"),
    repo.query("customer_entries"),
    repo.query("expenses"),
    repo.query("cash_movements", { index: "shift_id", equals: shift.id }),
    repo.query("reversals"),
  ]);
  const mine = (r) => r.shift_id === shift.id && counts(r);
  const kept = movements.filter(counts).sort((a, b) => (a.created_at < b.created_at ? -1 : 1));
  const figures = expectedCash({
    currency: shift.currency,
    opening_float: shift.opening_float,
    sales: sales.filter(mine).map((s) => ({ tenders: s.tenders })),
    payments: entries
      .filter((e) => e.kind === "payment" && mine(e))
      .map((e) => ({ method: e.method, amount: new Big(e.amount).abs().toFixed() })),
    expenses: expenses.filter(mine).map((e) => ({ method: e.method, amount: e.amount })),
    movements: kept.map((m) => ({ kind: m.kind, amount: m.amount })),
    refunds: reversals.filter(mine).flatMap((r) => r.refunds.map((f) => ({ method: f.method, amount: f.amount }))),
  });
  return { ...figures, movements: kept };
}

/** Close the open shift with the cash counted in the drawer. */
export async function closeShift({ repo, context, countedCash, note = "", now = Date.now }) {
  requireTill(context);
  const currency = context.currency;
  const counted = money(countedCash, currency);
  const cleanNote = clean(note);
  if (cleanNote.length > REASON_MAX) {
    throw new ShiftError("invalid_note", `The note is longer than ${REASON_MAX} characters.`);
  }
  const stores = ["meta", "shifts", "cash_movements", "sales", "customer_entries", "expenses", "reversals", "outbox"];
  return repo.transaction(stores, async () => {
    const shift = await currentShift(repo, context.register_id);
    if (!shift) throw new ShiftError("no_shift", "There is no open shift on this till.");
    const figures = await shiftFigures(repo, shift);
    const seq = await nextSeq(repo);
    const createdAt = new Date(now()).toISOString();
    const event = envelope("shift.closed", seq, createdAt, {
      close: {
        shift_id: shift.id,
        currency,
        counted_cash: counted,
        expected_cash: figures.expected,
        ...(cleanNote ? { note: cleanNote } : {}),
        closed_by_membership_id: context.seller_membership_id,
      },
    });
    const closed = {
      ...shift,
      status: "closed",
      closed_at: createdAt,
      closed_by_membership_id: context.seller_membership_id,
      counted_cash: formatAmount(counted, currency),
      expected_cash: figures.expected,
      difference: cashDifference({ currency, counted, expected: figures.expected }),
      breakdown: { ...figures, movements: undefined },
      close_note: cleanNote || null,
      close_event_id: event.event_id,
      close_sync_status: "pending", // pending → synced | needs_attention
      server_expected_cash: null,
      server_difference: null,
    };
    await repo.put("shifts", closed);
    await repo.put("outbox", outboxRow(event));
    return closed;
  });
}

/** Shifts on this till, newest first. */
export async function recentShifts(repo, registerId, limit = 20) {
  const rows = await repo.query("shifts");
  return rows
    .filter((s) => !registerId || s.register_id === registerId)
    .sort((a, b) => (a.opened_at < b.opened_at ? 1 : -1))
    .slice(0, limit);
}

/**
 * Mirror a push outcome onto the shift records an event made (called by the sync engine in
 * its settle transaction).
 */
export async function settleShiftEvent(repo, event, outcome, result) {
  const payload = event.payload ?? {};
  if (event.type === "shift.opened") {
    const shift = await repo.get("shifts", payload.shift.id);
    if (shift) {
      await repo.put("shifts", {
        ...shift,
        sync_status: outcome.sync_status,
        error_code: outcome.error_code ?? null,
        conflicts: outcome.conflicts ?? shift.conflicts ?? [],
      });
    }
  } else if (event.type === "cash.movement_recorded") {
    const movement = await repo.get("cash_movements", payload.movement.id);
    if (movement) {
      await repo.put("cash_movements", {
        ...movement,
        sync_status: outcome.sync_status,
        error_code: outcome.error_code ?? null,
        conflicts: outcome.conflicts ?? [],
      });
    }
  } else if (event.type === "shift.closed") {
    const shift = await repo.get("shifts", payload.close.shift_id);
    if (shift) {
      await repo.put("shifts", {
        ...shift,
        close_sync_status: outcome.sync_status,
        close_error_code: outcome.error_code ?? null,
        close_conflicts: outcome.conflicts ?? [],
        server_expected_cash: result?.expected_cash ?? shift.server_expected_cash ?? null,
        server_difference: result?.difference ?? shift.server_difference ?? null,
      });
    }
  }
}
