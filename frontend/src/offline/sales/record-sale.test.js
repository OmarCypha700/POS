import { afterEach, describe, expect, it } from "vitest";

import { closeRepos, CONTEXT, freshRepo, MILO, seedStock } from "../test-support";
import { recordSale, receiptNumber } from "./record-sale";

afterEach(closeRepos);

describe("recording a sale offline", () => {
  it("saves the sale, its outbox event, the sequence number and local stock together", async () => {
    const repo = freshRepo();
    await seedStock(repo);
    const sale = await recordSale({
      repo, context: CONTEXT, cart: [{ item: MILO, quantity: "2" }], tendered: "100",
    });

    expect(sale).toMatchObject({
      device_seq: 1, total: "70.00", change: "30.00", tendered: "100.00", sync_status: "pending",
    });
    expect(sale.receipt_no).toBe("ACC-R1-ABCD-000001");
    expect(await repo.getMeta("device_seq")).toBe(1);

    const [entry] = await repo.query("outbox");
    expect(entry).toMatchObject({ state: "pending", device_seq: 1, attempts: 0 });
    expect(entry.event.payload.sale).toMatchObject({
      id: sale.id, register_id: CONTEXT.register_id, currency: "GHS",
      totals: { subtotal: "70.00", total: "70.00" },
    });
    expect(entry.event.payload.sale.lines[0]).toMatchObject({ quantity: "2", unit_price: "35.00" });
    // v3 (step 3.1) still names the seller, so a later sign-in by someone else does not take
    // the credit (ADR-050).
    expect(entry.event.schema).toBe(6);
    expect(entry.event.payload.sale.tenders).toEqual([
      { id: expect.any(String), method: "cash", amount: "100.00", change: "30.00" },
    ]);
    expect(entry.event.payload.sale.seller_membership_id).toBe(CONTEXT.seller_membership_id);
    expect(sale.seller_membership_id).toBe(CONTEXT.seller_membership_id);

    const [stock] = await repo.query("stock_levels");
    expect(stock.on_hand).toBe("8.000");
  });

  it("records a split MoMo and cash payment, with change only from the cash", async () => {
    const repo = freshRepo();
    const sale = await recordSale({
      repo,
      context: CONTEXT,
      cart: [{ item: MILO, quantity: "1" }],
      payments: [
        { method: "momo", amount: "20", reference: " MP2401.A5 " },
        { method: "cash", amount: "20" },
        { method: "card", amount: "" }, // an empty extra row is ignored
      ],
    });
    expect(sale).toMatchObject({ total: "35.00", tendered: "40.00", change: "5.00" });
    expect(sale.tenders.map(({ id: _id, ...t }) => t)).toEqual([
      { method: "momo", amount: "20.00", reference: "MP2401.A5", change: "0.00" },
      { method: "cash", amount: "20.00", change: "5.00" },
    ]);
    const [entry] = await repo.query("outbox");
    expect(entry.event.payload.sale.tenders).toEqual(sale.tenders);
  });

  it.each([
    [[{ method: "card", amount: "40" }], "non_cash_over_total"],
    [[{ method: "momo", amount: "20" }, { method: "cash", amount: "10" }], "payment_short"],
    [[{ method: "cheque", amount: "35" }], "invalid_method"],
    [[{ method: "momo", amount: "0" }], "invalid_amount"],
    [[{ method: "momo", amount: "35", reference: "x".repeat(101) }], "invalid_reference"],
    [[{ method: "cash", amount: "" }], "invalid_amount"],
  ])("refuses a payment the till must not accept (%#)", async (payments, code) => {
    const repo = freshRepo();
    await expect(
      recordSale({ repo, context: CONTEXT, cart: [{ item: MILO, quantity: "1" }], payments }),
    ).rejects.toMatchObject({ code });
    expect(await repo.count("sales")).toBe(0);
    expect(await repo.count("outbox")).toBe(0);
  });

  it("sends a provider-confirmed payment as schema 8, naming the payment (step 6.3)", async () => {
    const repo = freshRepo();
    const attempt = "01900000-0000-7000-8000-000000000001";
    const sale = await recordSale({
      repo,
      context: { ...CONTEXT, payment_gateway: { name: "Paystack" } },
      cart: [{ item: MILO, quantity: "1" }],
      payments: [
        { method: "momo", amount: "20", reference: "acp_1", payment_attempt_id: attempt },
        { method: "cash", amount: "15" },
      ],
    });
    expect(sale.confirmed_by).toBe("Paystack");
    const [entry] = await repo.query("outbox");
    expect(entry.event.schema).toBe(8);
    expect(entry.event.payload.sale.tenders[0]).toMatchObject({ method: "momo", payment_attempt_id: attempt });
    expect(entry.event.payload.sale.tenders[1].payment_attempt_id).toBeUndefined();
  });

  it("numbers sales consecutively", async () => {
    const repo = freshRepo();
    for (let i = 0; i < 3; i += 1) {
      await recordSale({ repo, context: CONTEXT, cart: [{ item: MILO, quantity: "1" }], tendered: "35" });
    }
    const seqs = (await repo.query("sales")).map((s) => s.device_seq).sort();
    expect(seqs).toEqual([1, 2, 3]);
    expect(receiptNumber(CONTEXT, 12)).toBe("ACC-R1-ABCD-000012");
  });

  it.each([
    [[], "35", "empty_cart"],
    [[{ item: MILO, quantity: "0" }], "35", "invalid_quantity"],
    [[{ item: MILO, quantity: "1.0001" }], "35", "invalid_quantity"],
    [[{ item: MILO, quantity: "1" }], "34.99", "payment_short"],
    [[{ item: MILO, quantity: "1" }], "abc", "invalid_amount"],
  ])("refuses an invalid sale (%#) and writes nothing", async (cart, tendered, code) => {
    const repo = freshRepo();
    await expect(recordSale({ repo, context: CONTEXT, cart, tendered })).rejects.toMatchObject({ code });
    expect(await repo.count("sales")).toBe(0);
    expect(await repo.count("outbox")).toBe(0);
  });

  it("writes nothing at all if the event fails the shared contract", async () => {
    const repo = freshRepo();
    await seedStock(repo);
    const broken = { ...MILO, variant_id: "not-a-uuid" };
    await expect(
      recordSale({ repo, context: CONTEXT, cart: [{ item: broken, quantity: "1" }], tendered: "35" }),
    ).rejects.toMatchObject({ code: "invalid_event" });
    expect(await repo.count("sales")).toBe(0);
    expect(await repo.count("outbox")).toBe(0);
    expect(await repo.getMeta("device_seq")).toBeUndefined();
    expect((await repo.query("stock_levels"))[0].on_hand).toBe("10.000");
  });

  it("refuses to sell when nobody is signed in", async () => {
    const repo = freshRepo();
    await expect(
      recordSale({
        repo,
        context: { ...CONTEXT, seller_membership_id: undefined },
        cart: [{ item: MILO, quantity: "1" }],
        tendered: "35",
      }),
    ).rejects.toMatchObject({ code: "not_signed_in" });
    expect(await repo.count("sales")).toBe(0);
  });

  it("refuses to sell on a device that is not a till", async () => {
    const repo = freshRepo();
    await expect(
      recordSale({ repo, context: { ...CONTEXT, register_id: null }, cart: [{ item: MILO, quantity: "1" }], tendered: "35" }),
    ).rejects.toMatchObject({ code: "no_register" });
  });

  it("records discounts on the line and the sale, and names approvals (step 4.3)", async () => {
    const repo = freshRepo();
    await seedStock(repo);
    const approvals = [{ request_id: "0190a0b0-0000-7000-8000-000000000001", action: "sales.discount" }];
    const sale = await recordSale({
      repo,
      context: CONTEXT,
      cart: [{ item: MILO, quantity: "2", discount: { type: "percent", value: "10" } }],
      saleDiscount: { type: "amount", value: "3" },
      approvals,
      tendered: "60",
    });
    // 70.00 - 7.00 (10%) - 3.00 off the sale = 60.00
    expect(sale).toMatchObject({ total: "60.00", discount_total: "10.00", change: "0.00" });
    expect(sale.lines[0]).toMatchObject({ line_total: "70.00", line_discount: "7.00", net_total: "60.00" });
    expect(sale.sale_discount).toEqual({ type: "amount", value: "3", amount: "3.00" });

    const [entry] = await repo.query("outbox");
    expect(entry.event.schema).toBe(6);
    expect(entry.event.payload.sale).toMatchObject({
      totals: { subtotal: "70.00", discount_total: "10.00", total: "60.00" },
      discount: { type: "amount", value: "3" },
      approvals,
    });
    expect(entry.event.payload.sale.lines[0].discount).toEqual({ type: "percent", value: "10" });
  });

  it("refuses a discount bigger than the line, saving nothing", async () => {
    const repo = freshRepo();
    await seedStock(repo);
    await expect(
      recordSale({
        repo, context: CONTEXT, tendered: "35",
        cart: [{ item: MILO, quantity: "1", discount: { type: "amount", value: "40" } }],
      }),
    ).rejects.toMatchObject({ code: "discount_too_large" });
    expect(await repo.count("outbox")).toBe(0);
  });
});

describe("selling from batches (doc 30)", () => {
  const PARA = { ...MILO, track_batches: true };
  const context = { ...CONTEXT, batches_on: true, timezone: "Africa/Accra" };
  const at = () => new Date("2026-12-20T10:00:00Z").getTime();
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
  const sell = (repo, quantity) =>
    recordSale({ repo, context, cart: [{ item: PARA, quantity }], tendered: "1000", now: at });

  it("names the earliest batches in a v9 event and takes them off the till's own figures", async () => {
    const repo = freshRepo();
    await seedStock(repo, PARA);
    await repo.bulkPut("batch_levels", [batch(1, "2027-09-30", "7.000"), batch(2, "2027-01-15", "3.000")]);
    await sell(repo, "5");

    const [{ event }] = await repo.query("outbox");
    expect(event.schema).toBe(9);
    expect(event.payload.sale.lines[0].batches).toEqual([
      { batch_id: batch(2).batch_id, quantity: "3" },
      { batch_id: batch(1).batch_id, quantity: "2" },
    ]);
    const held = await repo.query("batch_levels");
    expect(held.map((b) => [b.number, b.on_hand])).toEqual([["B1", "5.000"], ["B2", "0.000"]]);
  });

  it("refuses a product whose only stock is expired, and saves nothing", async () => {
    const repo = freshRepo();
    await seedStock(repo, PARA);
    await repo.bulkPut("batch_levels", [batch(1, "2026-12-19", "10.000")]);
    await expect(sell(repo, "1")).rejects.toMatchObject({ code: "expired_batch" });
    expect(await repo.query("outbox")).toEqual([]);
    expect((await repo.query("stock_levels"))[0].on_hand).toBe("10.000");
  });
});
