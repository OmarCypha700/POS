import { describe, expect, it } from "vitest";

import { hasSizes, needsDefaultName, parseCodes, pickableVariants, unitOptions, variantLabel } from "./variant-logic";

const coke = {
  id: "p1",
  name: "Coke",
  track_stock: true,
  variant_id: "v1",
  variants: [
    { id: "v1", name: "330ml", sku: "C3", is_default: true, is_active: true },
    { id: "v2", name: "500ml", sku: null, is_default: false, is_active: true },
    { id: "v3", name: "1L", sku: null, is_default: false, is_active: false },
  ],
};
const bag = {
  id: "p2",
  name: "Carrier bag",
  track_stock: false,
  variant_id: "v9",
  variants: [{ id: "v9", name: "", sku: "BAG", is_default: true, is_active: true }],
};

describe("variants", () => {
  it("names a size after its product", () => {
    expect(variantLabel(coke, coke.variants[1])).toBe("Coke 500ml");
    expect(variantLabel(bag, bag.variants[0])).toBe("Carrier bag");
  });

  it("knows when a product has sizes and when the first one still needs a name", () => {
    expect(hasSizes(coke)).toBe(true);
    expect(hasSizes(bag)).toBe(false);
    expect(needsDefaultName(bag)).toBe(true);
    expect(needsDefaultName(coke)).toBe(false);
  });

  it("offers one row per size on sale, optionally stock-tracked only", () => {
    expect(pickableVariants([coke, bag])).toEqual([
      { variant_id: "v1", product_id: "p1", name: "Coke 330ml", sku: "C3" },
      { variant_id: "v2", product_id: "p1", name: "Coke 500ml", sku: null },
      { variant_id: "v9", product_id: "p2", name: "Carrier bag", sku: "BAG" },
    ]);
    expect(pickableVariants([coke, bag], { trackedOnly: true }).map((r) => r.variant_id)).toEqual(["v1", "v2"]);
  });

  it("falls back to the flattened fields of an older response", () => {
    const old = { id: "p3", name: "Rice", track_stock: true, variant_id: "v5", sku: "R" };
    expect(pickableVariants([old])).toEqual([{ variant_id: "v5", product_id: "p3", name: "Rice", sku: "R" }]);
  });

  it("reads a list of barcodes", () => {
    expect(parseCodes(" 111, 222 ,,333 ")).toEqual(["111", "222", "333"]);
    expect(parseCodes("")).toEqual([]);
  });
});

describe("unitOptions", () => {
  it("offers the usual units and keeps one a product already has", () => {
    expect(unitOptions()).toEqual(["each", "kg", "litre", "pack"]);
    expect(unitOptions("kg")).toEqual(["each", "kg", "litre", "pack"]);
    expect(unitOptions("bag")).toEqual(["each", "kg", "litre", "pack", "bag"]);
  });
});
