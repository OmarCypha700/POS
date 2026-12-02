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
      // Versions 3 (categories), 4 (customers) and 5 (expense categories) forget the cursor
      // so the next sync downloads everything.
      expect(await repo.getMeta("pull_cursor")).toBe(fromVersion < 5 ? undefined : 42);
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
