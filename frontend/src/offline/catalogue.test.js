import "fake-indexeddb/auto";

import { afterEach, describe, expect, it, vi } from "vitest";

import { ApiError } from "@/services/api/client";

import { activeCategories, catalogueSyncedAt, findByBarcode, sellableItems } from "./catalogue";
import { openTenantDb } from "./db";
import { createDexieRepository } from "./repo";
import { downloadCatalogue } from "./sync/catalogue-download";

let counter = 0;
const opened = [];

function freshRepo() {
  counter += 1;
  const db = openTenantDb(`catalogue-test-${counter}`);
  opened.push(db);
  return createDexieRepository(db);
}

afterEach(async () => {
  for (const db of opened.splice(0)) {
    db.close();
    await db.delete();
  }
});

const product = (id, name, extra = {}) => ({
  id, name, description: "", unit: "each", track_stock: true, is_active: true,
  server_version: 1, ...extra,
});
const variant = (id, productId, price, extra = {}) => ({
  id, product_id: productId, name: "", sku: null, is_default: true, is_active: true,
  price, price_version_id: `pv-${id}`, currency: "GHS", cost_price: null, server_version: 2,
  ...extra,
});

function snapshot() {
  return {
    cursor: 10,
    has_more: false,
    changes: {
      categories: [
        { id: "k2", name: "Food", sort_order: 1, is_active: true, server_version: 1 },
        { id: "k1", name: "Drinks", sort_order: 0, is_active: true, server_version: 1 },
        { id: "k3", name: "Gone", sort_order: 2, is_active: false, server_version: 1 },
      ],
      products: [
        product("p1", "Milo 400g", { category_id: "k1" }),
        product("p2", "Peak Milk", { category_id: "k1" }),
        product("p3", "Old", { is_active: false }),
        product("p4", "Sugar", { category_id: "k2" }),
      ],
      variants: [
        variant("v1", "p1", "35.0000", { sku: "MILO" }),
        variant("v2", "p2", "12.5000"),
        variant("v3", "p3", "1.0000"),
        variant("v4", "p4", "18.0000"),
      ],
      barcodes: [
        { id: "c1", variant_id: "v2", code: "6001", is_active: true, server_version: 3 },
        { id: "c2", variant_id: "v1", code: "9999", is_active: false, server_version: 4 },
      ],
      stock_levels: [
        { id: "s1", variant_id: "v1", branch_id: "b1", on_hand: "8.000", server_version: 5 },
        { id: "s2", variant_id: "v1", branch_id: "b2", on_hand: "3.000", server_version: 6 },
      ],
    },
  };
}

function fakeApi(handler) {
  return { get: vi.fn(handler) };
}

describe("catalogue download", () => {
  it("bootstraps a new device, then pulls only changes", async () => {
    const repo = freshRepo();
    const api = fakeApi(async (url) => {
      if (url === "/api/v1/sync/bootstrap") return snapshot();
      expect(url).toBe("/api/v1/sync/pull?cursor=10&limit=500");
      return {
        cursor: 12, has_more: false,
        changes: { products: [], variants: [variant("v1", "p1", "40.0000")], barcodes: [], stock_levels: [] },
      };
    });

    const first = await downloadCatalogue({ api, repo });
    expect(first).toMatchObject({ mode: "bootstrap", cursor: 10 });
    expect(await repo.count("products")).toBe(4);
    expect(await repo.count("categories")).toBe(3);
    expect(await catalogueSyncedAt(repo)).not.toBeNull();

    const second = await downloadCatalogue({ api, repo });
    expect(second).toMatchObject({ mode: "incremental", changed: 1, cursor: 12 });
    expect((await repo.get("variants", "v1")).price).toBe("40.0000");
  });

  it("follows has_more until the device is up to date", async () => {
    const repo = freshRepo();
    await repo.setMeta("pull_cursor", 0);
    const pages = [
      { cursor: 1, has_more: true, changes: { products: [product("p1", "A")] } },
      { cursor: 2, has_more: true, changes: { products: [product("p2", "B")] } },
      { cursor: 3, has_more: false, changes: { products: [product("p3", "C")] } },
    ];
    const api = fakeApi(async () => pages.shift());
    const result = await downloadCatalogue({ api, repo });
    expect(result).toMatchObject({ changed: 3, cursor: 3 });
    expect(api.get).toHaveBeenCalledTimes(3);
    expect(await repo.getMeta("pull_cursor")).toBe(3);
  });

  it("wipes and re-downloads when the server asks for a resync", async () => {
    const repo = freshRepo();
    await repo.setMeta("pull_cursor", 500);
    await repo.put("products", product("stale", "Gone after reset"));
    const api = fakeApi(async (url) => {
      if (url.startsWith("/api/v1/sync/pull")) {
        throw new ApiError({ status: 409, code: "resync_required" });
      }
      return snapshot();
    });
    const result = await downloadCatalogue({ api, repo });
    expect(result.mode).toBe("resync");
    expect(await repo.get("products", "stale")).toBeUndefined();
    expect(await repo.getMeta("pull_cursor")).toBe(10);
  });

  it("says which scope it holds, and replaces it all when that has changed", async () => {
    const repo = freshRepo();
    await repo.setMeta("pull_cursor", 500);
    await repo.setMeta("pull_scope", "member:1:1:all");
    await repo.put("variants", { id: "v-old", product_id: "p1", cost_price: "2", server_version: 1 });
    await repo.put("customers", { id: "c1", name: "Made here", server_version: 0 });
    const api = fakeApi(async (url) => {
      if (url.startsWith("/api/v1/sync/pull")) throw new ApiError({ status: 409, code: "resync_required" });
      return { ...snapshot(), scope: "till:b1" };
    });
    await downloadCatalogue({ api, repo });
    expect(api.get.mock.calls[0][0]).toContain("&scope=member%3A1%3A1%3Aall");
    expect(await repo.get("variants", "v-old")).toBeUndefined();
    expect(await repo.get("customers", "c1")).toBeDefined();
    expect(await repo.getMeta("pull_scope")).toBe("till:b1");
  });

  it("keeps the catalogue it has if downloading it again fails", async () => {
    const repo = freshRepo();
    await repo.setMeta("pull_cursor", 500);
    await repo.put("products", product("p1", "Still sold offline"));
    const api = fakeApi(async (url) => {
      const code = url.startsWith("/api/v1/sync/pull") ? "resync_required" : "network_error";
      throw new ApiError({ status: code === "network_error" ? 0 : 409, code });
    });
    await expect(downloadCatalogue({ api, repo })).rejects.toMatchObject({ code: "network_error" });
    expect(await repo.get("products", "p1")).toBeDefined();
    expect(await repo.getMeta("pull_cursor")).toBe(500);
  });

  it("keeps the old cursor when the network fails, so the next try resumes", async () => {
    const repo = freshRepo();
    await repo.setMeta("pull_cursor", 7);
    const api = fakeApi(async () => {
      throw new ApiError({ status: 0, code: "network_error" });
    });
    await expect(downloadCatalogue({ api, repo })).rejects.toMatchObject({ code: "network_error" });
    expect(await repo.getMeta("pull_cursor")).toBe(7);
  });
});

describe("till lookups", () => {
  async function loaded() {
    const repo = freshRepo();
    await repo.applyServerChanges(snapshot().changes, 10);
    return repo;
  }

  it("lists active categories in till order", async () => {
    expect((await activeCategories(await loaded())).map((c) => c.name)).toEqual(["Drinks", "Food"]);
  });

  it("filters by category, but a search looks everywhere", async () => {
    const repo = await loaded();
    const drinks = await sellableItems(repo, { categoryId: "k1" });
    expect(drinks.map((i) => i.name)).toEqual(["Milo 400g", "Peak Milk"]);
    expect(drinks[0].category_id).toBe("k1");
    const searched = await sellableItems(repo, { categoryId: "k1", search: "sug" });
    expect(searched.map((i) => i.name)).toEqual(["Sugar"]);
  });

  it("lists active priced products with stock for the till's branch", async () => {
    const items = await sellableItems(await loaded(), { branchId: "b1" });
    expect(items.map((i) => [i.name, i.on_hand])).toEqual([
      ["Milo 400g", "8.000"],
      ["Peak Milk", null],
      ["Sugar", null],
    ]);
    expect(items[0]).toMatchObject({ price: "35.0000", price_version_id: "pv-v1", currency: "GHS" });
  });

  it("searches by name, exact SKU and active barcode", async () => {
    const repo = await loaded();
    const names = async (search) => (await sellableItems(repo, { search })).map((i) => i.name);
    expect(await names("milk")).toEqual(["Peak Milk"]);
    expect(await names("milo")).toEqual(["Milo 400g"]);
    expect(await names("6001")).toEqual(["Peak Milk"]);
    expect(await names("9999")).toEqual([]); // barcode was removed
  });

  it("finds a product by scanned barcode", async () => {
    const repo = await loaded();
    expect((await findByBarcode(repo, "6001", { branchId: "b1" }))?.name).toBe("Peak Milk");
    expect(await findByBarcode(repo, "9999")).toBeNull();
    expect(await findByBarcode(repo, "nope")).toBeNull();
  });
});
