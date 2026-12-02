import "fake-indexeddb/auto";

import { afterEach, describe, expect, it } from "vitest";

import { openTenantDb, TENANT_DB_VERSIONS } from "../db";
import { createDexieRepository } from "./dexie";
import { runRepositoryContract } from "./repository.contract";

let counter = 0;
const opened = [];

async function freshRepo() {
  counter += 1;
  const db = openTenantDb(`test-${counter}`);
  await db.open();
  opened.push(db);
  return createDexieRepository(db);
}

afterEach(async () => {
  for (const db of opened.splice(0)) {
    db.close();
    await db.delete();
  }
});

describe("Dexie repository satisfies the contract", () => {
  runRepositoryContract(freshRepo);
});

describe("tenant database", () => {
  it("keeps one database per business", async () => {
    const a = createDexieRepository(openTenantDb("tenant-a"));
    const b = createDexieRepository(openTenantDb("tenant-b"));
    await a.put("products", { id: "p1", name: "A soap", server_version: 1 });
    expect(await b.get("products", "p1")).toBeUndefined();
    opened.push(a.db, b.db);
  });

  it("defines versions in ascending order", () => {
    const versions = TENANT_DB_VERSIONS.map((v) => v.version);
    expect(versions).toEqual([...versions].sort((x, y) => x - y));
  });
});
