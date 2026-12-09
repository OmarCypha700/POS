import { afterEach, describe, expect, it, vi } from "vitest";

import { recordPayment } from "../customers/customers";
import { recordExpense } from "../expenses/expenses";
import { recordSale } from "../sales/record-sale";
import { createSyncEngine } from "../sync/engine";
import { closeRepos, CONTEXT, fakeServer, freshRepo, MILO, seedStock } from "../test-support";
import {
  closeShift,
  currentShift,
  openShift,
  recentShifts,
  recordCashMovement,
  recordDrawerOpening,
  ShiftError,
  shiftFigures,
} from "./shifts";

afterEach(closeRepos);

const AMA = { id: "01930000-0000-7000-8000-0000000000c1", name: "Ama", phone: null, balance: "50.0000", server_version: 1 };

async function setup({ decide, extras } = {}) {
  const repo = freshRepo();
  await seedStock(repo);
  await repo.applyServerChanges({ customers: [AMA] }, 1);
  const server = fakeServer({ decide, extras });
  const engine = createSyncEngine({
    api: server.api, repo, random: () => 1, locks: null, downloadCatalogue: vi.fn(async () => ({})),
  });
  return { repo, server, engine };
}

const sell = (repo, payments) =>
  recordSale({ repo, context: CONTEXT, cart: [{ item: MILO, quantity: "1" }], payments });

describe("till shifts on the device", () => {
  it("opens a shift offline with its outbox event", async () => {
    const { repo } = await setup();
    const shift = await openShift({ repo, context: CONTEXT, openingFloat: "100" });
    expect(shift).toMatchObject({ status: "open", opening_float: "100.00", sync_status: "pending" });
    expect((await currentShift(repo, CONTEXT.register_id)).id).toBe(shift.id);
    const [entry] = await repo.query("outbox");
    expect(entry.event).toMatchObject({
      type: "shift.opened", schema: 1, device_seq: 1,
      payload: { shift: { id: shift.id, register_id: CONTEXT.register_id, opening_float: "100.00" } },
    });
  });

  it("refuses a second open shift on the same till", async () => {
    const { repo } = await setup();
    await openShift({ repo, context: CONTEXT, openingFloat: "0" });
    await expect(openShift({ repo, context: CONTEXT, openingFloat: "10" })).rejects.toMatchObject({ code: "shift_open" });
  });

  it("checks amounts, kinds and reasons for cash moves", async () => {
    const { repo } = await setup();
    await expect(recordCashMovement({ repo, context: CONTEXT, kind: "drop", amount: "5" }))
      .rejects.toMatchObject({ code: "no_shift" });
    await openShift({ repo, context: CONTEXT, openingFloat: "0" });
    await expect(recordCashMovement({ repo, context: CONTEXT, kind: "refund", amount: "5" }))
      .rejects.toBeInstanceOf(ShiftError);
    await expect(recordCashMovement({ repo, context: CONTEXT, kind: "payout", amount: "0", reason: "x" }))
      .rejects.toMatchObject({ code: "invalid_amount" });
    await expect(recordCashMovement({ repo, context: CONTEXT, kind: "payout", amount: "5" }))
      .rejects.toMatchObject({ code: "reason_required" });
    const drop = await recordCashMovement({ repo, context: CONTEXT, kind: "drop", amount: "5" });
    expect(drop).toMatchObject({ kind: "drop", amount: "5.00", reason: null });
  });

  it("links sales, debt payments and expenses to the open shift, and works out the expected cash", async () => {
    const { repo } = await setup();
    const before = await sell(repo, [{ method: "cash", amount: "35" }]); // before the shift
    const shift = await openShift({ repo, context: CONTEXT, openingFloat: "50" });
    const cash = await sell(repo, [{ method: "cash", amount: "50" }]); // 15 change → 35 in
    await sell(repo, [{ method: "momo", amount: "35" }]);
    const payment = await recordPayment({ repo, context: CONTEXT, customerId: AMA.id, method: "cash", amount: "20" });
    const expense = await recordExpense({ repo, context: CONTEXT, amount: "8" });
    await recordCashMovement({ repo, context: CONTEXT, kind: "pay_in", amount: "10", reason: "Change from bank" });
    await recordCashMovement({ repo, context: CONTEXT, kind: "payout", amount: "4", reason: "Porter" });
    await recordCashMovement({ repo, context: CONTEXT, kind: "drop", amount: "30" });

    expect(before.shift_id).toBeNull();
    expect(cash.shift_id).toBe(shift.id);
    expect(payment.shift_id).toBe(shift.id);
    expect(expense.shift_id).toBe(shift.id);
    const events = (await repo.query("outbox")).map((e) => e.event);
    const byType = (type) => events.filter((e) => e.type === type);
    expect(byType("sale.completed").map((e) => [e.schema, e.payload.sale.shift_id])).toEqual([
      [6, undefined], [6, shift.id], [6, shift.id],
    ]);
    expect(byType("customer.payment_recorded")[0]).toMatchObject({ schema: 2, payload: { payment: { shift_id: shift.id } } });
    expect(byType("expense.recorded")[0]).toMatchObject({ schema: 2, payload: { expense: { shift_id: shift.id } } });

    const figures = await shiftFigures(repo, shift);
    expect(figures).toMatchObject({
      opening_float: "50.00", cash_sales: "35.00", cash_debt_payments: "20.00", cash_expenses: "8.00",
      pay_ins: "10.00", payouts: "4.00", drops: "30.00", sales_count: 2,
      expected: "73.00", // 50 + 35 + 20 + 10 - 4 - 30 - 8
    });
    expect(figures.movements).toHaveLength(3);
  });

  it("closes with the count, the difference, and sends the expected cash; a closed shift takes no more", async () => {
    const { repo } = await setup();
    await openShift({ repo, context: CONTEXT, openingFloat: "100" });
    await sell(repo, [{ method: "cash", amount: "35" }]);
    const closed = await closeShift({ repo, context: CONTEXT, countedCash: "130", note: " short  by 5 " });
    expect(closed).toMatchObject({
      status: "closed", counted_cash: "130.00", expected_cash: "135.00", difference: "-5.00",
      close_note: "short by 5", close_sync_status: "pending",
    });
    expect(await currentShift(repo, CONTEXT.register_id)).toBeNull();
    const close = (await repo.query("outbox")).map((e) => e.event).find((e) => e.type === "shift.closed");
    expect(close.payload.close).toMatchObject({ counted_cash: "130.00", expected_cash: "135.00", note: "short by 5" });

    const after = await sell(repo, [{ method: "cash", amount: "35" }]);
    expect(after.shift_id).toBeNull();
    await expect(closeShift({ repo, context: CONTEXT, countedCash: "0" })).rejects.toMatchObject({ code: "no_shift" });
    expect(await recentShifts(repo, CONTEXT.register_id)).toHaveLength(1);
  });

  it("a whole shift made offline syncs once, and the server's figures are kept", async () => {
    const extras = (event) =>
      event.type === "shift.closed"
        ? { shift_id: event.payload.close.shift_id, expected_cash: "135.00", counted_cash: "135.00", difference: "0.00" }
        : {};
    const { repo, server, engine } = await setup({ extras }); // nothing is sent until the end
    await openShift({ repo, context: CONTEXT, openingFloat: "100" });
    await sell(repo, [{ method: "cash", amount: "35" }]);
    await recordCashMovement({ repo, context: CONTEXT, kind: "payout", amount: "5", reason: "Water" });
    const shift = await closeShift({ repo, context: CONTEXT, countedCash: "135" });

    await engine.syncNow();
    const sent = server.requests.at(-1).events.map((e) => e.type);
    expect(sent).toEqual(["shift.opened", "sale.completed", "cash.movement_recorded", "shift.closed"]);
    const stored = await repo.get("shifts", shift.id);
    expect(stored).toMatchObject({
      sync_status: "synced", close_sync_status: "synced", server_expected_cash: "135.00", server_difference: "0.00",
    });
    expect((await repo.query("cash_movements"))[0].sync_status).toBe("synced");

    await engine.syncNow(); // nothing left to send
    expect(server.requests.at(-1).events.map((e) => e.type)).toEqual(sent);
  });

  it("leaves out of the figures what the server refused", async () => {
    const { repo, engine } = await setup({
      decide: (event) => (event.type === "cash.movement_recorded" ? { reject: "unknown_shift" } : "accept"),
    });
    const shift = await openShift({ repo, context: CONTEXT, openingFloat: "10" });
    await recordCashMovement({ repo, context: CONTEXT, kind: "drop", amount: "5" });
    await engine.syncNow();
    expect((await repo.query("cash_movements"))[0].sync_status).toBe("needs_attention");
    expect((await shiftFigures(repo, shift)).expected).toBe("10.00");
  });
});

describe("cash drawer openings", () => {
  it("records a no-sale opening as an outbox event, linked to the open shift", async () => {
    const { repo, engine, server } = await setup();
    const outside = await recordDrawerOpening({ repo, context: CONTEXT, reason: "no_sale", note: "  change  for\n a 50 " });
    expect(outside).toMatchObject({ reason: "no_sale", note: "change for a 50", register_id: CONTEXT.register_id });
    expect(outside.shift_id).toBeUndefined();
    const shift = await openShift({ repo, context: CONTEXT, openingFloat: "0" });
    const sale = await sell(repo, [{ method: "cash", amount: "35" }]);
    const inside = await recordDrawerOpening({ repo, context: CONTEXT, reason: "cash_sale", saleId: sale.id });
    expect(inside).toMatchObject({ shift_id: shift.id, sale_id: sale.id });
    expect(inside.note).toBeUndefined();
    const events = (await repo.query("outbox")).map((row) => row.event).filter((e) => e.type === "drawer.opened");
    expect(events.map((e) => e.payload.opening.reason)).toEqual(["no_sale", "cash_sale"]);
    await engine.syncNow();
    const sent = server.requests.flatMap((body) => body.events).filter((e) => e.type === "drawer.opened");
    expect(sent).toHaveLength(2);
    const states = (await repo.query("outbox")).filter((row) => row.event.type === "drawer.opened").map((row) => row.state);
    expect(states).toEqual(["acked", "acked"]);
  });

  it("refuses an unknown reason or a long note, and needs a signed-in till", async () => {
    const { repo } = await setup();
    await expect(recordDrawerOpening({ repo, context: CONTEXT, reason: "because" })).rejects.toMatchObject({ code: "invalid_reason" });
    await expect(recordDrawerOpening({ repo, context: CONTEXT, reason: "no_sale", note: "x".repeat(201) }))
      .rejects.toMatchObject({ code: "invalid_reason" });
    await expect(recordDrawerOpening({ repo, context: { ...CONTEXT, seller_membership_id: null }, reason: "no_sale" }))
      .rejects.toMatchObject({ code: "not_signed_in" });
    expect(await repo.query("outbox")).toHaveLength(0);
  });
});
