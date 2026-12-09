import { afterEach, describe, expect, it, vi } from "vitest";

import { dayBounds } from "@/domain/time";

import { createSyncEngine } from "../sync/engine";
import { closeRepos, CONTEXT, fakeServer, freshRepo } from "../test-support";
import {
  activeExpenseCategories,
  expensesBetween,
  expenseTotals,
  recordExpense,
} from "./expenses";

afterEach(closeRepos);

const TRANSPORT = { id: "01930000-0000-7000-8000-0000000000e1", name: "Transport", sort_order: 0, is_active: true, server_version: 1 };
const RENT = { id: "01930000-0000-7000-8000-0000000000e2", name: "Rent", sort_order: 1, is_active: false, server_version: 2 };

async function setup(decide) {
  const repo = freshRepo();
  await repo.applyServerChanges({ expense_categories: [TRANSPORT, RENT] }, 1);
  const server = fakeServer({ decide });
  const engine = createSyncEngine({
    api: server.api, repo, random: () => 1, locks: null, downloadCatalogue: vi.fn(async () => ({})),
  });
  return { repo, server, engine };
}

describe("expenses on the device", () => {
  it("lists only active categories, in order", async () => {
    const { repo } = await setup();
    expect((await activeExpenseCategories(repo)).map((c) => c.name)).toEqual(["Transport"]);
  });

  it("records an expense offline with its outbox event in one transaction", async () => {
    const { repo } = await setup();
    const expense = await recordExpense({
      repo, context: CONTEXT, amount: "15", categoryId: TRANSPORT.id, note: "  Trotro   to market ",
    });
    expect(expense).toMatchObject({
      amount: "15.00", method: "cash", category_name: "Transport", note: "Trotro to market",
      sync_status: "pending", reference: null,
    });
    const [entry] = await repo.query("outbox");
    expect(entry.event).toMatchObject({
      type: "expense.recorded", schema: 2, device_seq: 1,
      payload: {
        expense: {
          id: expense.id, amount: "15.00", method: "cash", category_id: TRANSPORT.id,
          register_id: CONTEXT.register_id, note: "Trotro to market",
          recorded_by_membership_id: CONTEXT.seller_membership_id,
        },
      },
    });
    expect(await repo.getMeta("device_seq")).toBe(1);
  });

  it("keeps a reference only for recorded methods", async () => {
    const { repo } = await setup();
    const momo = await recordExpense({ repo, context: CONTEXT, amount: "120", method: "momo", reference: " ECG-1 " });
    const cash = await recordExpense({ repo, context: CONTEXT, amount: "5", reference: "ignored" });
    expect([momo.reference, cash.reference]).toEqual(["ECG-1", null]);
  });

  it("works without a category, or on a device that is not a till", async () => {
    const { repo } = await setup();
    const office = { ...CONTEXT, register_id: null };
    const expense = await recordExpense({ repo, context: office, amount: "300" });
    const [entry] = await repo.query("outbox");
    expect(entry.event.payload.expense).toMatchObject({ register_id: null, category_id: null });
    expect(expense.category_name).toBeNull();
  });

  it("refuses bad input and saves nothing", async () => {
    const { repo } = await setup();
    const base = { repo, context: CONTEXT, amount: "5" };
    await expect(recordExpense({ ...base, amount: "0" })).rejects.toMatchObject({ code: "invalid_amount" });
    await expect(recordExpense({ ...base, amount: "abc" })).rejects.toMatchObject({ code: "invalid_amount" });
    await expect(recordExpense({ ...base, method: "credit" })).rejects.toMatchObject({ code: "invalid_method" });
    await expect(recordExpense({ ...base, note: "x".repeat(201) })).rejects.toMatchObject({ code: "invalid_note" });
    await expect(recordExpense({ ...base, categoryId: "nope" })).rejects.toMatchObject({ code: "unknown_category" });
    await expect(
      recordExpense({ ...base, context: { ...CONTEXT, seller_membership_id: null } }),
    ).rejects.toMatchObject({ code: "not_signed_in" });
    expect(await repo.count("expenses")).toBe(0);
    expect(await repo.count("outbox")).toBe(0);
  });
});

describe("today's expenses", () => {
  it("are listed newest first with totals by method", async () => {
    const { repo } = await setup();
    const at = (d, h) => () => Date.UTC(2026, 11, d, h);
    await recordExpense({ repo, context: CONTEXT, amount: "15", now: at(2, 9) });
    await recordExpense({ repo, context: CONTEXT, amount: "120", method: "momo", now: at(2, 11) });
    await recordExpense({ repo, context: CONTEXT, amount: "7.5", now: at(1, 23) });
    const { from, to } = dayBounds("2026-12-02", "Africa/Accra");
    const today = await expensesBetween(repo, from, to);
    expect(today.map((e) => e.amount)).toEqual(["120.00", "15.00"]);
    expect(expenseTotals(today, "GHS")).toEqual({
      count: 2, total: "135.00", by_method: { momo: "120.00", cash: "15.00" },
    });
  });
});

describe("syncing expenses", () => {
  it("an offline day of expenses syncs once and is marked sent", async () => {
    const { repo, server, engine } = await setup();
    await recordExpense({ repo, context: CONTEXT, amount: "15" });
    await recordExpense({ repo, context: CONTEXT, amount: "120", method: "momo" });
    await engine.syncNow();
    await engine.syncNow();
    expect(server.requests).toHaveLength(1);
    expect(server.requests[0].events.map((e) => e.type)).toEqual(["expense.recorded", "expense.recorded"]);
    const rows = await repo.query("expenses");
    expect(rows.every((e) => e.sync_status === "synced")).toBe(true);
  });

  it("a rejected expense needs attention and stops counting", async () => {
    const { repo, engine } = await setup(() => ({ reject: "currency_mismatch" }));
    await recordExpense({ repo, context: CONTEXT, amount: "15" });
    await engine.syncNow();
    const [row] = await repo.query("expenses");
    expect(row).toMatchObject({ sync_status: "needs_attention", error_code: "currency_mismatch" });
    expect(expenseTotals([row], "GHS").count).toBe(0);
    expect(await engine.needsAttention()).toHaveLength(1);
  });
});
