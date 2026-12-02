import { expect, it } from "vitest";

import { REPOSITORY_METHODS } from "./index";

/**
 * Behaviour every LocalRepository adapter must have (doc 06 §2). Call from an adapter's
 * test file with a factory returning a fresh, empty repository.
 * @param {() => Promise<import("./index").LocalRepository>} makeRepo
 */
export function runRepositoryContract(makeRepo) {
  it("implements every contract method", async () => {
    const repo = await makeRepo();
    for (const method of REPOSITORY_METHODS) expect(typeof repo[method]).toBe("function");
  });

  it("puts, gets and counts records", async () => {
    const repo = await makeRepo();
    await repo.put("products", { id: "p1", name: "Milo", server_version: 1 });
    await repo.bulkPut("products", [
      { id: "p2", name: "Peak", server_version: 2 },
      { id: "p3", name: "Sugar", server_version: 3 },
    ]);
    expect((await repo.get("products", "p1")).name).toBe("Milo");
    expect(await repo.count("products")).toBe(3);
    expect(await repo.get("products", "missing")).toBeUndefined();
  });

  it("queries by index", async () => {
    const repo = await makeRepo();
    await repo.bulkPut("variants", [
      { id: "v1", product_id: "p1", sku: "A", server_version: 1 },
      { id: "v2", product_id: "p2", sku: "B", server_version: 2 },
    ]);
    const rows = await repo.query("variants", { index: "product_id", equals: "p2" });
    expect(rows.map((r) => r.id)).toEqual(["v2"]);
  });

  it("rolls back everything written in a failed transaction", async () => {
    const repo = await makeRepo();
    await expect(
      repo.transaction(["products", "meta"], async () => {
        await repo.put("products", { id: "p1", name: "Milo", server_version: 1 });
        await repo.setMeta("pull_cursor", 99);
        throw new Error("power cut");
      }),
    ).rejects.toThrow("power cut");
    expect(await repo.get("products", "p1")).toBeUndefined();
    expect(await repo.getMeta("pull_cursor")).toBeUndefined();
  });

  it("stores meta values of any JSON type", async () => {
    const repo = await makeRepo();
    await repo.setMeta("pull_cursor", 42);
    await repo.setMeta("context", { branch_id: "b1" });
    expect(await repo.getMeta("pull_cursor")).toBe(42);
    expect(await repo.getMeta("context")).toEqual({ branch_id: "b1" });
  });

  it("applies pulled changes and the cursor together", async () => {
    const repo = await makeRepo();
    await repo.applyServerChanges(
      {
        products: [{ id: "p1", name: "Milo", server_version: 5 }],
        variants: [{ id: "v1", product_id: "p1", sku: null, server_version: 6 }],
        barcodes: [{ id: "c1", variant_id: "v1", code: "123", is_active: true, server_version: 7 }],
        stock_levels: [
          { id: "s1", variant_id: "v1", branch_id: "b1", on_hand: "4.000", server_version: 8 },
        ],
      },
      8,
    );
    expect(await repo.count("products")).toBe(1);
    expect(await repo.count("stock_levels")).toBe(1);
    expect(await repo.getMeta("pull_cursor")).toBe(8);

    // Later versions of the same rows replace the earlier ones.
    await repo.applyServerChanges({ products: [{ id: "p1", name: "Milo 500g", server_version: 9 }] }, 9);
    expect((await repo.get("products", "p1")).name).toBe("Milo 500g");
    expect(await repo.count("products")).toBe(1);
  });

  it("deletes single records", async () => {
    const repo = await makeRepo();
    await repo.bulkPut("products", [
      { id: "p1", name: "A", server_version: 1 },
      { id: "p2", name: "B", server_version: 2 },
    ]);
    await repo.delete("products", "p1");
    expect(await repo.get("products", "p1")).toBeUndefined();
    expect(await repo.count("products")).toBe(1);
  });

  it("clears stores", async () => {
    const repo = await makeRepo();
    await repo.put("products", { id: "p1", name: "Milo", server_version: 1 });
    await repo.clear(["products"]);
    expect(await repo.count("products")).toBe(0);
  });
}
