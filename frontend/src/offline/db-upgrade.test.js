import "fake-indexeddb/auto";

import Dexie from "dexie";
import { afterEach, describe, expect, it } from "vitest";

import { openTenantDb, TENANT_DB_VERSIONS, tenantDbName } from "./db";
import { createDexieRepository } from "./repo";
import { recordSale } from "./sales/record-sale";
import { CONTEXT, MILO, seedStock } from "./test-support";

/**
 * Local database upgrades must never lose data, especially unsent sales
 * (doc 11 exit criterion 5).
 */

const names = [];
afterEach(async () => {
  for (const name of names.splice(0)) await Dexie.delete(name);
});

function uniqueTenant() {
  const id = `upgrade-${Math.random().toString(36).slice(2)}`;
  names.push(tenantDbName(id));
  return id;
}

describe("local database upgrades", () => {
  it.each(TENANT_DB_VERSIONS.slice(0, -1).map((v) => v.version))(
    "keeps catalogue data when upgrading from version %i to the current version",
    async (fromVersion) => {
      const tenant = uniqueTenant();
      const old = openTenantDb(tenant, { upTo: fromVersion });
      await old.table("products").put({ id: "p1", name: "Milo", server_version: 1 });
      await old.table("meta").put({ key: "pull_cursor", value: 42 });
      old.close();

      const repo = createDexieRepository(openTenantDb(tenant));
      expect((await repo.get("products", "p1")).name).toBe("Milo");
      // Version 10 forgets the cursor (what a till may hold changed), so the next sync
      // downloads everything.
      expect(await repo.getMeta("pull_cursor")).toBeUndefined();
      expect(await repo.count("customers")).toBe(0);
      expect(await repo.count("expenses")).toBe(0);
      expect(await repo.count("categories")).toBe(0);
      await repo.close();
    },
  );

  it("keeps unsent sales when upgrading from version 2 to the current version", async () => {
    const tenant = uniqueTenant();
    const old = openTenantDb(tenant, { upTo: 2 });
    await old.table("sales").put({ id: "s1", device_seq: 1, created_at: "x", sync_status: "pending" });
    await old.table("outbox").put({
      event_id: "e1", idempotency_key: "e1", state: "pending", device_seq: 1, created_at: "x",
    });
    await old.table("meta").put({ key: "device_seq", value: 1 });
    old.close();

    const repo = createDexieRepository(openTenantDb(tenant));
    expect(await repo.count("sales")).toBe(1);
    expect((await repo.query("outbox"))[0].state).toBe("pending");
    expect(await repo.getMeta("device_seq")).toBe(1);
    await repo.close();
  });

  it("keeps customers, debts and their unsent events when upgrading from version 4", async () => {
    const tenant = uniqueTenant();
    const old = openTenantDb(tenant, { upTo: 4 });
    await old.table("customers").put({ id: "c1", name: "Ama", local: true, balance: "0.00" });
    await old.table("customer_entries").put({ id: "x1", customer_id: "c1", event_id: "e1", amount: "50.00" });
    await old.table("outbox").put({
      event_id: "e1", idempotency_key: "e1", state: "pending", device_seq: 1, created_at: "x",
    });
    old.close();

    const repo = createDexieRepository(openTenantDb(tenant));
    expect((await repo.get("customers", "c1")).local).toBe(true);
    expect(await repo.count("customer_entries")).toBe(1);
    expect((await repo.query("outbox"))[0].state).toBe("pending");
    await repo.close();
  });

  it("keeps unsent expenses when upgrading from version 5, and adds shifts", async () => {
    const tenant = uniqueTenant();
    const old = openTenantDb(tenant, { upTo: 5 });
    await old.table("meta").put({ key: "pull_cursor", value: "42" });
    await old.table("expenses").put({ id: "x1", created_at: "2026-12-01T10:00:00Z", sync_status: "pending" });
    await old.table("outbox").put({
      event_id: "e1", idempotency_key: "e1", state: "pending", device_seq: 1, created_at: "x",
    });
    old.close();

    const repo = createDexieRepository(openTenantDb(tenant));
    expect(await repo.getMeta("pull_cursor")).toBeUndefined(); // version 10
    expect(await repo.count("expenses")).toBe(1);
    expect((await repo.query("outbox"))[0].state).toBe("pending");
    await repo.put("shifts", { id: "s1", register_id: "r1", status: "open", opened_at: "x" });
    expect(await repo.query("shifts", { index: "status", equals: "open" })).toHaveLength(1);
    await repo.close();
  });

  it("adds held sales (version 7) and keeps everything from version 6", async () => {
    const tenant = uniqueTenant();
    const old = openTenantDb(tenant, { upTo: 6 });
    await old.table("meta").put({ key: "pull_cursor", value: "42" });
    await old.table("shifts").put({ id: "s1", register_id: "r1", status: "open", opened_at: "x" });
    await old.table("outbox").put({
      event_id: "e1", idempotency_key: "e1", state: "pending", device_seq: 1, created_at: "x",
    });
    old.close();

    const repo = createDexieRepository(openTenantDb(tenant));
    expect(await repo.getMeta("pull_cursor")).toBeUndefined(); // version 10
    expect(await repo.count("shifts")).toBe(1);
    expect((await repo.query("outbox"))[0].state).toBe("pending");
    await repo.put("held_sales", { id: "h1", register_id: "r1", held_at: "x" });
    expect(await repo.query("held_sales", { index: "register_id", equals: "r1" })).toHaveLength(1);
    await repo.close();
  });

  it("adds voids and returns (version 8) and keeps unsent sales and held sales from version 7", async () => {
    const tenant = uniqueTenant();
    const old = openTenantDb(tenant, { upTo: 7 });
    await old.table("held_sales").put({ id: "h1", register_id: "r1", held_at: "x" });
    await old.table("sales").put({ id: "s1", device_seq: 1, created_at: "x", sync_status: "pending" });
    await old.table("outbox").put({
      event_id: "e1", idempotency_key: "e1", state: "pending", device_seq: 1, created_at: "x",
    });
    old.close();

    const repo = createDexieRepository(openTenantDb(tenant));
    expect(await repo.count("held_sales")).toBe(1);
    expect((await repo.get("sales", "s1")).sync_status).toBe("pending");
    expect((await repo.query("outbox"))[0].state).toBe("pending");
    await repo.put("reversals", { id: "r1", sale_id: "s1", created_at: "y", sync_status: "pending" });
    expect(await repo.query("reversals", { index: "sale_id", equals: "s1" })).toHaveLength(1);
    await repo.close();
  });

  it("adds offline approval keys (version 9) and keeps unsent voids and returns from version 8", async () => {
    const tenant = uniqueTenant();
    const old = openTenantDb(tenant, { upTo: 8 });
    await old.table("reversals").put({ id: "r1", sale_id: "s1", created_at: "y", sync_status: "pending" });
    await old.table("outbox").put({
      event_id: "e2", idempotency_key: "e2", state: "pending", device_seq: 2, created_at: "y",
    });
    old.close();

    const repo = createDexieRepository(openTenantDb(tenant));
    expect((await repo.get("reversals", "r1")).sync_status).toBe("pending");
    expect((await repo.query("outbox"))[0].state).toBe("pending");
    await repo.put("approval_keys", { id: "k1", membership_id: "m1", wrapped: new Uint8Array([1, 2, 3]).buffer });
    expect(await repo.query("approval_keys", { index: "membership_id", equals: "m1" })).toHaveLength(1);
    await repo.close();
  });

  it("adds batches (version 11) and downloads everything again, keeping unsent sales", async () => {
    const tenant = "upgrade-batches";
    const old = openTenantDb(tenant, { upTo: 10 });
    await old.table("meta").put({ key: "pull_cursor", value: "42" });
    await old.table("sales").put({ id: "s1", device_seq: 1, sync_status: "pending" });
    old.close();
    const repo = createDexieRepository(openTenantDb(tenant));
    expect(await repo.query("batch_levels")).toEqual([]);
    expect(await repo.query("sales")).toHaveLength(1);
    expect(await repo.getMeta("pull_cursor")).toBeUndefined();
    await repo.close();
  });

  it("keeps unsent sales across a future schema version", async () => {
    // Simulates the next release adding a version: unsent sales must survive it.
    const tenant = uniqueTenant();
    const current = createDexieRepository(openTenantDb(tenant));
    await seedStock(current);
    await recordSale({ repo: current, context: CONTEXT, cart: [{ item: MILO, quantity: "1" }], tendered: "35" });
    await current.close();

    const next = new Dexie(tenantDbName(tenant));
    for (const { version, stores } of TENANT_DB_VERSIONS) next.version(version).stores(stores);
    const latest = TENANT_DB_VERSIONS.at(-1);
    next
      .version(latest.version + 1)
      .stores({ ...latest.stores, outbox: `${latest.stores.outbox}, next_attempt_at` });
    const repo = createDexieRepository(next);
    const [entry] = await repo.query("outbox");
    expect(entry).toMatchObject({ state: "pending", device_seq: 1 });
    expect(await repo.count("sales")).toBe(1);
    expect(await repo.getMeta("device_seq")).toBe(1);
    await repo.close();
  });
});
