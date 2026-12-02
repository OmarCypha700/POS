import { afterEach, describe, expect, it, vi } from "vitest";

import { createCustomer, recordPayment } from "../customers/customers";
import { recordExpense } from "../expenses/expenses";
import { recordSale } from "../sales/record-sale";
import { createSyncEngine } from "../sync/engine";
import { closeRepos, CONTEXT, fakeServer, freshRepo, MILO } from "../test-support";
import { deviceDaySummary } from "./daily-summary";

afterEach(closeRepos);

const SOAP = {
  ...MILO,
  product_id: "01930000-0000-7000-8000-000000000201",
  variant_id: "01930000-0000-7000-8000-000000000202",
  name: "Key Soap",
  price: "6.50",
  track_stock: false,
};

// 2 Dec 2026, 10:00 in Accra (UTC+0).
const at = (minute = 0, day = 2, hour = 10) => () => Date.UTC(2026, 11, day, hour, minute);

async function setup() {
  const repo = freshRepo();
  // Milo has a cost price on this device; the soap does not.
  await repo.put("variants", { id: MILO.variant_id, product_id: MILO.product_id, cost_price: "25.0000", server_version: 1 });
  await repo.put("variants", { id: SOAP.variant_id, product_id: SOAP.product_id, cost_price: null, server_version: 1 });
  return repo;
}

/** The same offline day as backend tests/test_daily_summary.py. */
async function recordTheDay(repo) {
  const { customer } = await createCustomer({ repo, context: CONTEXT, name: "Ama", now: at(0) });
  await recordSale({ repo, context: CONTEXT, cart: [{ item: MILO, quantity: "2" }], tendered: "100", now: at(1) });
  await recordSale({
    repo, context: CONTEXT, now: at(2),
    cart: [{ item: MILO, quantity: "1" }, { item: SOAP, quantity: "1" }],
    payments: [{ method: "momo", amount: "20" }, { method: "cash", amount: "25" }],
  });
  await recordSale({
    repo, context: CONTEXT, now: at(3), customerId: customer.id, cart: [{ item: MILO, quantity: "2" }],
    payments: [{ method: "cash", amount: "20" }, { method: "credit", amount: "50" }],
  });
  await recordPayment({ repo, context: CONTEXT, customerId: customer.id, method: "cash", amount: "30", now: at(4) });
  await recordPayment({ repo, context: CONTEXT, customerId: customer.id, method: "momo", amount: "10", now: at(5) });
  await recordExpense({ repo, context: CONTEXT, amount: "15", now: at(6) });
  await recordExpense({ repo, context: CONTEXT, amount: "120", method: "momo", now: at(7) });
}

describe("this device's daily summary", () => {
  it("adds up an offline day exactly as the server does", async () => {
    const repo = await setup();
    await recordTheDay(repo);
    const day = await deviceDaySummary(repo, { date: "2026-12-02", timeZone: "Africa/Accra", currency: "GHS" });
    // Same figures as backend test_an_offline_day_adds_up_on_the_server.
    expect(day.sales).toEqual({ count: 3, total: "181.50" });
    expect(day.takings).toEqual({ cash: "111.50", momo: "20.00", card: "0.00", bank_transfer: "0.00", credit: "50.00" });
    expect(day.credit_given).toBe("50.00");
    expect(day.debts_collected.total).toBe("40.00");
    expect(day.money_in).toMatchObject({ total: "171.50", by_method: { cash: "141.50" } });
    expect(day.expenses.total).toBe("135.00");
    expect(day.cash_expected).toBe("126.50");
    expect(day.gross_profit).toEqual({
      amount: "50.00", revenue_counted: "175.00", lines_without_cost: 1, estimate_partial: true,
    });
    expect(day.unsent).toBe(8 - 1); // everything except the customer itself is a day record
  });

  it("only counts the business day, in the business's timezone", async () => {
    const repo = await setup();
    // 16:00 UTC on 1 Dec is 01:00 on 2 Dec in Tokyo.
    await recordSale({ repo, context: CONTEXT, cart: [{ item: MILO, quantity: "1" }], tendered: "35", now: at(0, 1, 16) });
    await recordExpense({ repo, context: CONTEXT, amount: "5", now: at(59, 1, 14) });
    const tokyo = (date) => deviceDaySummary(repo, { date, timeZone: "Asia/Tokyo", currency: "GHS" });
    expect([(await tokyo("2026-12-01")).sales.count, (await tokyo("2026-12-01")).expenses.total]).toEqual([0, "5.00"]);
    expect([(await tokyo("2026-12-02")).sales.count, (await tokyo("2026-12-02")).expenses.total]).toEqual([1, "0.00"]);
    const accra = await deviceDaySummary(repo, { date: "2026-12-01", currency: "GHS" });
    expect([accra.sales.count, accra.expenses.count]).toEqual([1, 1]);
  });

  it("leaves out what the server rejected and counts what is not sent yet", async () => {
    const repo = await setup();
    const server = fakeServer({
      decide: (event) => (event.type === "expense.recorded" ? { reject: "currency_mismatch" } : "accept"),
    });
    const engine = createSyncEngine({ api: server.api, repo, locks: null, downloadCatalogue: vi.fn(async () => ({})) });
    const now = () => Date.now();
    await recordSale({ repo, context: CONTEXT, cart: [{ item: MILO, quantity: "1" }], tendered: "35", now });
    await recordExpense({ repo, context: CONTEXT, amount: "5", now });
    const today = new Date().toISOString().slice(0, 10);
    const before = await deviceDaySummary(repo, { date: today, currency: "GHS" });
    expect([before.unsent, before.expenses.count]).toEqual([2, 1]);
    await engine.syncNow();
    const after = await deviceDaySummary(repo, { date: today, currency: "GHS" });
    expect([after.unsent, after.sales.count, after.expenses.count]).toEqual([0, 1, 0]);
  });

  it("treats sales saved before split payments as cash", async () => {
    const repo = await setup();
    await repo.put("sales", {
      id: "old", device_seq: 1, created_at: "2026-12-02T09:00:00.000Z", sync_status: "synced",
      total: "35.00", tendered: "50.00", change: "15.00",
      lines: [{ variant_id: MILO.variant_id, quantity: "1", line_total: "35.00" }],
    });
    const day = await deviceDaySummary(repo, { date: "2026-12-02", currency: "GHS" });
    expect(day.takings.cash).toBe("35.00");
    expect(day.gross_profit.amount).toBe("10.00");
  });
});
