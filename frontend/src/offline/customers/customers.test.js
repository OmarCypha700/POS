import { afterEach, describe, expect, it, vi } from "vitest";

import { recordSale, SaleError } from "../sales/record-sale";
import { createSyncEngine } from "../sync/engine";
import { closeRepos, CONTEXT, fakeServer, freshRepo, MILO, seedStock } from "../test-support";
import {
  createCustomer,
  CustomerError,
  creditLimitWarning,
  displayBalance,
  getCustomer,
  listCustomers,
  normalisePhone,
  recordPayment,
  totalOwed,
} from "./customers";

afterEach(closeRepos);

const cart = (quantity = "2") => [{ item: MILO, quantity }];

async function setup() {
  const repo = freshRepo();
  await seedStock(repo);
  const server = fakeServer();
  const engine = createSyncEngine({
    api: server.api,
    repo,
    random: () => 1,
    locks: null,
    downloadCatalogue: vi.fn(async () => ({})),
  });
  return { repo, server, engine };
}

describe("phone numbers", () => {
  it("are normalised like the server does", () => {
    expect(normalisePhone(" 024 412-3456 ")).toBe("0244123456");
    expect(normalisePhone("+233 (24) 412.3456")).toBe("+233244123456");
    expect(normalisePhone("")).toBeNull();
    expect(() => normalisePhone("call me")).toThrow(CustomerError);
  });
});

describe("customers on the device", () => {
  it("adds a customer offline with its outbox event in the same transaction", async () => {
    const { repo } = await setup();
    const { customer, duplicates } = await createCustomer({
      repo, context: CONTEXT, name: "  Ama   Serwaa ", phone: "024 412 3456", creditLimit: "200",
    });
    expect(customer).toMatchObject({
      name: "Ama Serwaa", phone: "0244123456", credit_limit: "200.00", local: true,
      sync_status: "pending", balance: "0.00",
    });
    expect(duplicates).toEqual([]);
    const [entry] = await repo.query("outbox");
    expect(entry.event).toMatchObject({
      type: "customer.created", schema: 1, device_seq: 1,
      payload: { customer: { id: customer.id, name: "Ama Serwaa", phone: "0244123456", credit_limit: "200.00" } },
    });
  });

  it("allows a phone number another customer has, and says so", async () => {
    const { repo } = await setup();
    const { customer: first } = await createCustomer({ repo, context: CONTEXT, name: "Kofi", phone: "0244123456" });
    const { duplicates } = await createCustomer({ repo, context: CONTEXT, name: "Kofi M.", phone: "024-412-3456" });
    expect(duplicates.map((c) => c.id)).toEqual([first.id]);
    expect(await repo.count("customers")).toBe(2);
  });

  it("refuses an empty name or a bad credit limit", async () => {
    const { repo } = await setup();
    await expect(createCustomer({ repo, context: CONTEXT, name: " " })).rejects.toMatchObject({ code: "invalid_name" });
    await expect(
      createCustomer({ repo, context: CONTEXT, name: "Ama", creditLimit: "lots" }),
    ).rejects.toMatchObject({ code: "invalid_credit_limit" });
    expect(await repo.count("outbox")).toBe(0);
  });
});

describe("selling on credit", () => {
  it("records the sale and the debt together, and the balance includes it", async () => {
    const { repo } = await setup();
    const { customer } = await createCustomer({ repo, context: CONTEXT, name: "Ama" });
    const sale = await recordSale({
      repo, context: CONTEXT, cart: cart(), customerId: customer.id,
      payments: [{ method: "cash", amount: "20" }, { method: "credit", amount: "50" }],
    });
    expect(sale).toMatchObject({ credit: "50.00", customer_id: customer.id, customer_name: "Ama", change: "0.00" });
    const [, saleEntry] = (await repo.query("outbox")).sort((a, b) => a.device_seq - b.device_seq);
    expect(saleEntry.event.schema).toBe(6);
    expect(saleEntry.event.payload.sale.customer_id).toBe(customer.id);
    expect(saleEntry.event.payload.sale.tenders.map((t) => t.method)).toEqual(["cash", "credit"]);

    const found = await getCustomer(repo, customer.id);
    expect(found.owed).toBe("50.0000");
    expect(found.entries).toMatchObject([{ kind: "credit_sale", amount: "50.00", sale_id: sale.id }]);
  });

  it("needs a customer, one that is on this device", async () => {
    const { repo } = await setup();
    const payments = [{ method: "credit", amount: "70" }];
    await expect(recordSale({ repo, context: CONTEXT, cart: cart(), payments })).rejects.toMatchObject({
      code: "no_customer",
    });
    await expect(
      recordSale({ repo, context: CONTEXT, cart: cart(), payments, customerId: "01930000-0000-7000-8000-00000000ffff" }),
    ).rejects.toBeInstanceOf(SaleError);
    expect(await repo.count("sales")).toBe(0);
    expect(await repo.count("outbox")).toBe(0);
  });

  it("cannot put more on credit than the total (credit gives no change)", async () => {
    const { repo } = await setup();
    const { customer } = await createCustomer({ repo, context: CONTEXT, name: "Ama" });
    await expect(
      recordSale({ repo, context: CONTEXT, cart: cart(), customerId: customer.id, payments: [{ method: "credit", amount: "80" }] }),
    ).rejects.toMatchObject({ code: "non_cash_over_total" });
  });

  it("can name a customer on a sale paid in full", async () => {
    const { repo } = await setup();
    const { customer } = await createCustomer({ repo, context: CONTEXT, name: "Ama" });
    const sale = await recordSale({ repo, context: CONTEXT, cart: cart(), tendered: "70", customerId: customer.id });
    expect(sale.credit).toBe("0.00");
    expect(await repo.count("customer_entries")).toBe(0);
  });

  it("warns, never blocks, past the credit limit", () => {
    const customer = { credit_limit: "100.0000" };
    expect(creditLimitWarning(customer, "60", "40")).toBeNull();
    expect(creditLimitWarning(customer, "60", "41")).toEqual({ limit: "100.0000", after: "101.0000" });
    expect(creditLimitWarning({ credit_limit: null }, "1000", "1")).toBeNull();
  });
});

describe("payments", () => {
  it("record a payment offline and lower what is owed", async () => {
    const { repo } = await setup();
    const { customer } = await createCustomer({ repo, context: CONTEXT, name: "Ama" });
    await recordSale({ repo, context: CONTEXT, cart: cart(), customerId: customer.id, payments: [{ method: "credit", amount: "70" }] });
    const entry = await recordPayment({
      repo, context: CONTEXT, customerId: customer.id, method: "momo", amount: "30", reference: " MP123 ",
    });
    expect(entry).toMatchObject({ kind: "payment", amount: "-30", method: "momo", reference: "MP123" });
    expect(entry.receipt_no).toBe("ACC-R1-ABCD-P000003");
    const event = (await repo.query("outbox")).find((e) => e.event.type === "customer.payment_recorded").event;
    expect(event.payload.payment).toMatchObject({
      id: entry.id, customer_id: customer.id, amount: "30.00", method: "momo", reference: "MP123",
      register_id: CONTEXT.register_id, recorded_by_membership_id: CONTEXT.seller_membership_id,
    });
    expect((await getCustomer(repo, customer.id)).owed).toBe("40.0000");
  });

  it("work on a device that is not a till", async () => {
    const { repo } = await setup();
    const { customer } = await createCustomer({ repo, context: CONTEXT, name: "Ama" });
    const office = { ...CONTEXT, register_id: null, register_code: null };
    const entry = await recordPayment({ repo, context: office, customerId: customer.id, method: "cash", amount: "5" });
    expect(entry.receipt_no).toBe("PAY-ABCD-P000002");
  });

  it("allow paying more than owed (held as credit)", async () => {
    const { repo } = await setup();
    const { customer } = await createCustomer({ repo, context: CONTEXT, name: "Ama" });
    await recordPayment({ repo, context: CONTEXT, customerId: customer.id, method: "cash", amount: "10" });
    expect((await getCustomer(repo, customer.id)).owed).toBe("-10.0000");
  });

  it("refuse a bad amount, method or unknown customer, saving nothing", async () => {
    const { repo } = await setup();
    const { customer } = await createCustomer({ repo, context: CONTEXT, name: "Ama" });
    const base = { repo, context: CONTEXT, customerId: customer.id, method: "cash", amount: "5" };
    await expect(recordPayment({ ...base, amount: "0" })).rejects.toMatchObject({ code: "invalid_amount" });
    await expect(recordPayment({ ...base, method: "credit" })).rejects.toMatchObject({ code: "invalid_method" });
    await expect(
      recordPayment({ ...base, customerId: "01930000-0000-7000-8000-00000000ffff" }),
    ).rejects.toMatchObject({ code: "unknown_customer" });
    expect(await repo.count("customer_entries")).toBe(0);
    expect(await repo.count("outbox")).toBe(1); // just the customer
  });
});

describe("balance after syncing", () => {
  it("an offline day syncs once and the pulled balance replaces the local sum", async () => {
    const { repo, server, engine } = await setup();
    const { customer } = await createCustomer({ repo, context: CONTEXT, name: "Ama" });
    await recordSale({ repo, context: CONTEXT, cart: cart(), customerId: customer.id, payments: [{ method: "credit", amount: "70" }] });
    await recordPayment({ repo, context: CONTEXT, customerId: customer.id, method: "cash", amount: "25" });
    expect((await getCustomer(repo, customer.id)).owed).toBe("45.0000");

    await engine.syncNow();
    await engine.syncNow(); // nothing left to send: still one request
    expect(server.requests).toHaveLength(1);
    expect(server.requests[0].events.map((e) => e.type)).toEqual([
      "customer.created", "sale.completed", "customer.payment_recorded",
    ]);
    const entries = await repo.query("customer_entries");
    expect(entries.every((e) => e.sync_status === "synced" && e.customer_version > 100)).toBe(true);
    expect((await repo.get("customers", customer.id)).sync_status).toBe("synced");
    // Sent but not pulled yet: still counted once.
    expect((await getCustomer(repo, customer.id)).owed).toBe("45.0000");

    // The pull brings the server's balance, which already includes both entries.
    await repo.applyServerChanges(
      { customers: [{ id: customer.id, name: "Ama", phone: null, credit_limit: null, is_active: true, balance: "45.0000", details_version: 1, server_version: server.customerVersion }] },
      7,
    );
    const pulled = await getCustomer(repo, customer.id);
    expect(pulled.local).toBeUndefined();
    expect(pulled.owed).toBe("45.0000");
    // Balance equals the server's ledger sum (balance), not double-counted.
  });

  it("an older pulled balance still adds the entries it does not include", () => {
    const customer = { balance: "70.0000", server_version: 5 };
    const entries = [
      { amount: "70.00", customer_version: 5, sync_status: "synced", created_at: "1" },
      { amount: "-20", customer_version: 6, sync_status: "synced", created_at: "2" },
      { amount: "-5", customer_version: null, sync_status: "pending", created_at: "3" },
      { amount: "99", customer_version: null, sync_status: "needs_attention", created_at: "4" },
    ];
    expect(displayBalance(customer, entries)).toBe("45.0000");
  });

  it("a rejected payment stops counting and needs attention", async () => {
    const repo = freshRepo();
    const server = fakeServer({
      decide: (event) => (event.type === "customer.payment_recorded" ? { reject: "currency_mismatch" } : "accept"),
    });
    const engine = createSyncEngine({ api: server.api, repo, locks: null, downloadCatalogue: vi.fn(async () => ({})) });
    const { customer } = await createCustomer({ repo, context: CONTEXT, name: "Ama" });
    await recordPayment({ repo, context: CONTEXT, customerId: customer.id, method: "cash", amount: "10" });
    await engine.syncNow();
    const [entry] = await repo.query("customer_entries");
    expect(entry).toMatchObject({ sync_status: "needs_attention", error_code: "currency_mismatch" });
    expect((await getCustomer(repo, customer.id)).owed).toBe("0.0000");
    expect(await engine.needsAttention()).toHaveLength(1);
  });

  it("a resync never wipes customers made here and not yet sent", async () => {
    const { repo } = await setup();
    await createCustomer({ repo, context: CONTEXT, name: "Ama" });
    const { CATALOGUE_STORES } = await import("../db");
    expect(CATALOGUE_STORES).not.toContain("customers");
  });
});

describe("lists", () => {
  it("search by name or phone, filter to those owing, and total what is owed", async () => {
    const { repo } = await setup();
    const { customer: ama } = await createCustomer({ repo, context: CONTEXT, name: "Ama", phone: "0244111222" });
    const { customer: kofi } = await createCustomer({ repo, context: CONTEXT, name: "Kofi" });
    await createCustomer({ repo, context: CONTEXT, name: "Esi" });
    await recordSale({ repo, context: CONTEXT, cart: cart("1"), customerId: ama.id, payments: [{ method: "credit", amount: "35" }] });
    await recordPayment({ repo, context: CONTEXT, customerId: kofi.id, method: "cash", amount: "3" });

    expect((await listCustomers(repo)).map((c) => c.name)).toEqual(["Ama", "Esi", "Kofi"]);
    expect((await listCustomers(repo, { search: "kof" })).map((c) => c.name)).toEqual(["Kofi"]);
    expect((await listCustomers(repo, { search: "111 222" })).map((c) => c.name)).toEqual(["Ama"]);
    const owing = await listCustomers(repo, { owing: true });
    expect(owing.map((c) => c.name)).toEqual(["Ama"]);
    expect(totalOwed(await listCustomers(repo))).toBe("35.0000");
  });
});
