import { afterEach, describe, expect, it } from "vitest";

import { approveOffline, enrolOfflineKey } from "../approvals/offline-keys";
import { getCustomer } from "../customers/customers";
import { createCustomer } from "../customers/customers";
import { deviceDaySummary } from "../reports/daily-summary";
import { openShift, shiftFigures, currentShift } from "../shifts/shifts";
import { createSyncEngine } from "../sync/engine";
import { closeRepos, CONTEXT, fakeServer, freshRepo, MILO, seedStock } from "../test-support";
import { recordSale } from "./record-sale";
import {
  leftOf, ownMinutesAgo, providerPaymentFor, recordReversal, refundableOf, returnableSale, reversalsOf, worthOf,
} from "./reverse-sale";

afterEach(closeRepos);

const SUGAR = {
  ...MILO,
  product_id: "01930000-0000-7000-8000-000000000201",
  variant_id: "01930000-0000-7000-8000-000000000202",
  price_version_id: "01930000-0000-7000-8000-000000000203",
  name: "Sugar 1kg",
  price: "12.0000",
};

async function setUp({ payments, customerId = null, discount = null } = {}) {
  const repo = freshRepo();
  await seedStock(repo, MILO);
  await seedStock(repo, SUGAR);
  const sale = await recordSale({
    repo,
    context: CONTEXT,
    cart: [
      { item: MILO, quantity: "3", discount },
      { item: SUGAR, quantity: "2" },
    ],
    payments: payments ?? [{ method: "cash", amount: "200" }],
    customerId,
  });
  return { repo, sale };
}

async function returnable(repo, sale) {
  return returnableSale(sale, { local: await reversalsOf(repo, sale.id) });
}

async function stock(repo, item) {
  const [level] = await repo.query("stock_levels", { index: "variant_id", equals: item.variant_id });
  return level.on_hand;
}

describe("voids and returns on the till (step 4.4)", () => {
  it("voids a whole sale: stock back, everything refunded, one event, the sale unchanged", async () => {
    const { repo, sale } = await setUp();
    const view = await returnable(repo, sale);
    expect(refundableOf(view).total).toBe("129.00");
    const voided = await recordReversal({
      repo, context: CONTEXT, sale: view, kind: "void",
      refunds: [{ method: "cash", amount: "129.00" }], reason: "Rang up by mistake",
    });
    expect(voided).toMatchObject({ kind: "void", refund_total: "129.00", sync_status: "pending" });
    expect(await stock(repo, MILO)).toBe("10.000");
    expect(await stock(repo, SUGAR)).toBe("10.000");
    const [, entry] = (await repo.query("outbox")).sort((a, b) => a.device_seq - b.device_seq);
    expect(entry.event.type).toBe("sale.voided");
    expect(entry.event.payload.void).toMatchObject({ sale_id: sale.id, reason: "Rang up by mistake" });
    expect(entry.event.payload.void.lines).toBeUndefined();
    expect((await repo.get("sales", sale.id)).total).toBe("129.00");
    const after = await returnable(repo, sale);
    expect(after.fully_returned).toBe(true);
    await expect(
      recordReversal({ repo, context: CONTEXT, sale: after, kind: "void", refunds: [], reason: "again" }),
    ).rejects.toMatchObject({ code: "already_returned" });
  });

  it("returns some items bit by bit, worth what they cost after discount, and never more than is left", async () => {
    const { repo, sale } = await setUp({ discount: { type: "percent", value: "10" } });
    let view = await returnable(repo, sale); // Milo 105.00 - 10.50 = 94.50 for 3
    const items = [{ line_id: sale.lines[0].id, quantity: "1" }, { line_id: sale.lines[1].id, quantity: "1", restock: false }];
    expect(worthOf(view, items).refund_total).toBe("43.50");
    await recordReversal({
      repo, context: CONTEXT, sale: view, kind: "return", items,
      refunds: [{ method: "cash", amount: "43.50" }], reason: "Damaged tin",
    });
    expect(await stock(repo, MILO)).toBe("8.000");
    expect(await stock(repo, SUGAR)).toBe("8.000"); // written off: not back on the shelf
    view = await returnable(repo, sale);
    expect(view.lines.map(leftOf)).toEqual(["2", "1"]);
    await expect(
      recordReversal({
        repo, context: CONTEXT, sale: view, kind: "return",
        items: [{ line_id: sale.lines[0].id, quantity: "3" }],
        refunds: [{ method: "cash", amount: "94.50" }], reason: "x",
      }),
    ).rejects.toMatchObject({ code: "over_return" });
    await expect(
      recordReversal({
        repo, context: CONTEXT, sale: view, kind: "void", refunds: [], reason: "x",
      }),
    ).rejects.toMatchObject({ code: "already_returned" });
  });

  it("refuses refunds that do not add up or go past what was paid that way", async () => {
    const { repo, sale } = await setUp();
    const view = await returnable(repo, sale);
    const items = [{ line_id: sale.lines[1].id, quantity: "1" }];
    const attempt = (refunds) =>
      recordReversal({ repo, context: CONTEXT, sale: view, kind: "return", items, refunds, reason: "x" });
    await expect(attempt([{ method: "cash", amount: "10.00" }])).rejects.toMatchObject({ code: "refund_mismatch" });
    await expect(attempt([{ method: "momo", amount: "12.00" }])).rejects.toMatchObject({ code: "over_refund" });
    await expect(attempt([{ method: "cash", amount: "12.00" }])).resolves.toMatchObject({ refund_total: "12.00" });
  });

  it("takes a credit sale's return off the customer's debt, offline", async () => {
    const repo0 = freshRepo();
    const { customer } = await createCustomer({ repo: repo0, context: CONTEXT, name: "Akosua" });
    await seedStock(repo0, MILO);
    await seedStock(repo0, SUGAR);
    const sale = await recordSale({
      repo: repo0, context: CONTEXT,
      cart: [{ item: MILO, quantity: "3" }, { item: SUGAR, quantity: "2" }],
      payments: [{ method: "cash", amount: "29" }, { method: "credit", amount: "100" }],
      customerId: customer.id,
    });
    expect((await getCustomer(repo0, customer.id)).owed).toBe("100.0000");
    const view = await returnable(repo0, sale);
    await recordReversal({
      repo: repo0, context: CONTEXT, sale: view, kind: "return",
      items: [{ line_id: sale.lines[0].id, quantity: "1" }],
      refunds: [{ method: "credit", amount: "35.00" }], reason: "Wrong flavour",
    });
    expect((await getCustomer(repo0, customer.id)).owed).toBe("65.0000");
  });

  it("knows whether the cashier is voiding their own sale within minutes", async () => {
    const { repo, sale } = await setUp();
    const view = await returnable(repo, sale);
    const made = new Date(view.created_at).getTime();
    expect(ownMinutesAgo(view, CONTEXT.seller_membership_id, made + 3 * 60_000)).toBe(3);
    expect(ownMinutesAgo(view, "someone-else", made)).toBeNull();
  });

  it("takes cash refunds out of the shift's expected cash and shows refunds on the day", async () => {
    const repo = freshRepo();
    await seedStock(repo, MILO);
    await openShift({ repo, context: CONTEXT, openingFloat: "100" });
    const sale = await recordSale({
      repo, context: CONTEXT, cart: [{ item: MILO, quantity: "1" }], payments: [{ method: "cash", amount: "50" }],
    });
    await recordReversal({
      repo, context: CONTEXT, sale: await returnable(repo, sale), kind: "void",
      refunds: [{ method: "cash", amount: "35.00" }], reason: "Mistake",
    });
    const figures = await shiftFigures(repo, await currentShift(repo, CONTEXT.register_id));
    expect(figures).toMatchObject({ cash_sales: "35.00", cash_refunds: "35.00", expected: "100.00" });
    const day = await deviceDaySummary(repo, { date: sale.created_at.slice(0, 10), timeZone: "UTC", currency: "GHS" });
    expect(day).toMatchObject({ net_sales: "0.00", refunds: { count: 1, total: "35.00" }, cash_expected: "0.00", unsent: 2 });
  });

  it("marks the void as sent once the server accepts it", async () => {
    const { repo, sale } = await setUp();
    const voided = await recordReversal({
      repo, context: CONTEXT, sale: await returnable(repo, sale), kind: "void",
      refunds: [{ method: "cash", amount: "129.00" }], reason: "Mistake",
    });
    const server = fakeServer({ extras: (e) => (e.type === "sale.voided" ? { refund_total: "129.00" } : {}) });
    const engine = createSyncEngine({ api: server.api, repo });
    await engine.syncNow();
    expect(await repo.get("reversals", voided.id)).toMatchObject({ sync_status: "synced", server_refund_total: "129.00" });
  });

  it("reads a sale looked up on the server, adding returns this till has not sent yet", () => {
    const fromServer = {
      id: "s1", receipt_no: "ACC-R2-0001", currency: "GHS", device_created_at: "2026-12-03T08:00:00Z",
      total: "47.00", membership: "m2", customer_id: null,
      lines: [
        { id: "l1", product_name: "Milo", variant: "v1", quantity: "1", net_total: "35.00", returned_quantity: "0.000" },
        { id: "l2", product_name: "Sugar", variant: "v2", quantity: "2", net_total: "12.00", returned_quantity: "1.000" },
      ],
      tenders: [{ method: "momo", amount: "47.00", change: "0.00" }],
      reversals: [{ id: "r1", refunds: [{ method: "momo", amount: "6.00" }] }],
    };
    const local = [{ id: "r2", lines: [{ sale_line_id: "l1", quantity: "1" }], refunds: [{ method: "cash", amount: "35.00" }] }];
    const view = returnableSale(fromServer, { local, fromServer: true });
    expect(view.lines.map(leftOf)).toEqual(["0", "1"]);
    expect(refundableOf(view)).toMatchObject({ momo: "41.00", total: "6.00" });
  });

  it("saves a void and a discounted sale approved without internet as signed v2 and v7 events", async () => {
    const { repo, sale } = await setUp();
    const api = {
      createOfflineKey: async (b) => ({
        id: "01938a00-0000-7000-8000-0000000000a1", membership_id: b.approver_id, name: "Ama",
        actions: ["sales.void", "sales.discount"], limits: { "sales.discount": { max_percent: null } },
        expires_at: new Date(Date.now() + 86_400_000).toISOString(),
      }),
    };
    const key = await enrolOfflineKey({ repo, api, approverId: "01938a00-0000-7000-8000-0000000000b2", pin: "4826", iterations: 1000 });
    const view = await returnable(repo, sale);
    const id = "01938a00-0000-7000-8000-0000000000c3";
    const approval = await approveOffline({
      repo, keyId: key.id, pin: "4826",
      fields: { action: "sales.void", record_id: id, target_type: "sale", target_id: sale.id, amount: "129.00",
        currency: "GHS", requested_by: CONTEXT.seller_membership_id },
    });
    const voided = await recordReversal({
      repo, context: CONTEXT, sale: view, kind: "void", id, approvals: [approval],
      refunds: [{ method: "cash", amount: "129.00" }], reason: "Mistake",
    });
    expect(voided.id).toBe(id);
    const events = (await repo.query("outbox")).map((e) => e.event);
    expect(events.find((e) => e.type === "sale.voided")).toMatchObject({ schema: 2 });

    const saleId = "01938a00-0000-7000-8000-0000000000d4";
    const discount = await approveOffline({
      repo, keyId: key.id, pin: "4826",
      fields: { action: "sales.discount", record_id: saleId, target_type: "sale", target_id: saleId, amount: "10.50",
        currency: "GHS", percent: "10.00", requested_by: CONTEXT.seller_membership_id },
    });
    const discounted = await recordSale({
      repo, context: CONTEXT, cart: [{ item: MILO, quantity: "3", discount: { type: "percent", value: "10" } }],
      payments: [{ method: "cash", amount: "100" }], approvals: [discount], saleId,
    });
    expect(discounted.id).toBe(saleId);
    const event = (await repo.query("outbox")).map((e) => e.event).find((e) => e.payload.sale?.id === saleId);
    expect(event).toMatchObject({ schema: 7 });
    expect(event.payload.sale.approvals[0].offline.percent).toBe("10.00");
  });

  it("sends a refund back through the provider as a v3 event only when the cashier chose it (step 6.4)", async () => {
    const attempt = "01900000-0000-7000-8000-000000000001";
    const context = { ...CONTEXT, payment_gateway: { name: "Paystack" } };
    const { repo, sale } = await setUp({
      payments: [
        { method: "momo", amount: "100", reference: "acp_1", payment_attempt_id: attempt },
        { method: "cash", amount: "29" },
      ],
    });
    const view = await returnable(repo, sale);
    expect(providerPaymentFor(view, "momo")).toMatchObject({ payment_attempt_id: attempt });
    expect(providerPaymentFor(view, "cash")).toBeNull();

    const voided = await recordReversal({
      repo, context, sale: view, kind: "void", reason: "Wrong items",
      refunds: [
        { method: "momo", amount: "100.00", payment_attempt_id: attempt, reference: "ignored" },
        { method: "cash", amount: "29.00", payment_attempt_id: attempt },
      ],
    });
    expect(voided.provider_name).toBe("Paystack");
    expect(voided.refunds).toMatchObject([
      { method: "momo", amount: "100.00", payment_attempt_id: attempt },
      { method: "cash", amount: "29.00" },
    ]);
    const entry = (await repo.query("outbox")).find((e) => e.event.type === "sale.voided");
    expect(entry.event.schema).toBe(3);
    expect(voided.refunds[0].reference).toBeUndefined();
    expect(voided.refunds[1].payment_attempt_id).toBeUndefined();
    expect(entry.event.payload.void.refunds[0].payment_attempt_id).toBe(attempt);
  });

  it("keeps a momo refund sent by hand as before when the cashier did not choose the provider", async () => {
    const attempt = "01900000-0000-7000-8000-000000000001";
    const { repo, sale } = await setUp({
      payments: [{ method: "momo", amount: "129", reference: "acp_1", payment_attempt_id: attempt }],
    });
    const view = await returnable(repo, sale);
    const voided = await recordReversal({
      repo, context: CONTEXT, sale: view, kind: "void", reason: "Wrong items",
      refunds: [{ method: "momo", amount: "129.00", reference: "MM123" }],
    });
    expect(voided.provider_name).toBeNull();
    expect(voided.refunds).toMatchObject([{ method: "momo", amount: "129.00", reference: "MM123" }]);
    const entry = (await repo.query("outbox")).find((e) => e.event.type === "sale.voided");
    expect(entry.event.schema).toBe(1);
  });
});

describe("returns to batches (doc 30)", () => {
  const PARA = { ...MILO, track_batches: true };
  const context = { ...CONTEXT, batches_on: true, timezone: "Africa/Accra" };
  const batch = (n, expiry_date, on_hand) => ({
    id: `level-${n}`,
    batch_id: `01930000-0000-7000-8000-00000000b00${n}`,
    number: `B${n}`,
    expiry_date,
    variant_id: PARA.variant_id,
    branch_id: CONTEXT.branch_id,
    on_hand,
    server_version: n,
  });

  /** Sells 3 from the earlier batch and 2 from the later. */
  async function sellTwoBatches() {
    const repo = freshRepo();
    await seedStock(repo, PARA);
    await repo.bulkPut("batch_levels", [batch(1, "2027-01-15", "3.000"), batch(2, "2027-09-30", "7.000")]);
    const sale = await recordSale({
      repo, context, cart: [{ item: PARA, quantity: "5" }], tendered: "1000",
      now: () => Date.parse("2026-12-20T10:00:00Z"),
    });
    return { repo, sale };
  }

  async function giveBack(repo, sale, quantity, amount, on) {
    await recordReversal({
      repo, context, kind: "return", sale: await returnable(repo, sale),
      items: [{ line_id: sale.lines[0].id, quantity, restock: true }],
      refunds: [{ method: "cash", amount }], reason: "Wrong item",
      now: () => Date.parse(on),
    });
  }

  async function sellAndReturn(returnedOn) {
    const { repo, sale } = await sellTwoBatches();
    await giveBack(repo, sale, "3", "105.00", returnedOn);
    const held = await repo.query("batch_levels");
    const [stock] = await repo.query("stock_levels");
    return { batches: held.map((b) => b.on_hand), stock: stock.on_hand };
  }

  it("refills the later-expiring batch first", async () => {
    expect(await sellAndReturn("2026-12-21T10:00:00Z")).toEqual({
      batches: ["1.000", "7.000"], stock: "8.000",
    });
  });

  it("does not fill the same batch twice over two returns", async () => {
    const { repo, sale } = await sellTwoBatches();
    await giveBack(repo, sale, "2", "70.00", "2026-12-21T10:00:00Z");
    await giveBack(repo, sale, "3", "105.00", "2026-12-21T11:00:00Z");
    expect((await repo.query("batch_levels")).map((b) => b.on_hand)).toEqual(["3.000", "7.000"]);
  });

  it("leaves expired goods out of stock", async () => {
    expect(await sellAndReturn("2027-02-01T10:00:00Z")).toEqual({
      batches: ["0.000", "7.000"], stock: "7.000",
    });
  });
});
