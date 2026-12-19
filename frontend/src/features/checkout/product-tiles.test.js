import { describe, expect, it } from "vitest";

import { allOutOfStock, priceRange, productTiles } from "./product-tiles";

const item = (product_name, variant_name, price, on_hand = "5.000") => ({
  product_id: product_name,
  variant_id: `${product_name}-${variant_name}`,
  product_name,
  variant_name,
  name: variant_name ? `${product_name} ${variant_name}` : product_name,
  price,
  track_stock: true,
  on_hand,
});

describe("productTiles", () => {
  it("shows a product's variants as one tile named for the product", () => {
    const tiles = productTiles([
      item("Don Simon", "Multifruit", "12.0000"),
      item("Bread", "", "8.0000"),
      item("Don Simon", "Delight", "10.0000"),
    ]);
    expect(tiles.map((t) => [t.name, t.options.length])).toEqual([["Bread", 1], ["Don Simon", 2]]);
    expect(tiles[1].options.map((o) => o.variant_name)).toEqual(["Delight", "Multifruit"]);
  });

  it("names a tile for the variant when only one is listed", () => {
    expect(productTiles([item("Don Simon", "Delight", "10")])[0].name).toBe("Don Simon Delight");
  });

  it("orders sizes by number", () => {
    const [tile] = productTiles([item("Oil", "1000ml", "30"), item("Oil", "330ml", "12")]);
    expect(tile.options.map((o) => o.variant_name)).toEqual(["330ml", "1000ml"]);
  });
});

describe("productTiles order", () => {
  it("follows the arranged order before the names", () => {
    const [tile] = productTiles([
      { ...item("Juice", "Apple", "5"), sort_order: 2 },
      { ...item("Juice", "Mango", "5"), sort_order: 1 },
    ]);
    expect(tile.options.map((o) => o.variant_name)).toEqual(["Mango", "Apple"]);
  });
});

describe("priceRange", () => {
  it("gives one price when they match, else the lowest and highest", () => {
    expect(priceRange([item("A", "x", "10"), item("A", "y", "10.0000")], "GHS")).toBe("GHS 10.00");
    expect(priceRange([item("A", "x", "12"), item("A", "y", "9")], "GHS")).toBe("GHS 9.00 to GHS 12.00");
  });
});

describe("allOutOfStock", () => {
  it("is true only when every option is counted and gone", () => {
    expect(allOutOfStock([item("A", "x", "1", "0.000"), item("A", "y", "1", "-1.000")])).toBe(true);
    expect(allOutOfStock([item("A", "x", "1", "0.000"), item("A", "y", "1", "2.000")])).toBe(false);
    expect(allOutOfStock([item("A", "x", "1", null)])).toBe(false);
  });
});
