import { describe, expect, it } from "vitest";

import {
  LOW_STOCK_AT,
  addItem,
  amountDue,
  cartTotals,
  changeQuantity,
  discountLabel,
  discountOverLimit,
  formatQuantity,
  isOutOfStock,
  isValidQuantity,
  parseDiscount,
  removeLine,
  setLineDiscount,
  setQuantity,
  stockLevel,
  stockWarning,
  suggestedCash,
} from "./cart";

const milo = { variant_id: "v1", name: "Milo", price: "35.0000", track_stock: true, on_hand: "3.000" };
const sugar = { variant_id: "v2", name: "Sugar", price: "18.0000", track_stock: true, on_hand: null };
const service = { variant_id: "v3", name: "Charging", price: "2.0000", track_stock: false, on_hand: null };

describe("cart", () => {
  it("adds items and increases the quantity of repeated items", () => {
    let cart = addItem([], milo);
    cart = addItem(cart, sugar);
    cart = addItem(cart, milo);
    expect(cart.map((l) => [l.item.name, l.quantity])).toEqual([["Milo", "2"], ["Sugar", "1"]]);
  });

  it("changes, sets and removes quantities", () => {
    let cart = addItem([], milo);
    cart = changeQuantity(cart, "v1", 2);
    expect(cart[0].quantity).toBe("3");
    cart = setQuantity(cart, "v1", "1.5");
    expect(cart[0].quantity).toBe("1.5");
    cart = changeQuantity(cart, "v1", -2);
    expect(cart).toEqual([]);
    expect(removeLine(addItem([], milo), "v1")).toEqual([]);
  });

  it("validates typed quantities", () => {
    expect(isValidQuantity("2")).toBe(true);
    expect(isValidQuantity("0.250")).toBe(true);
    for (const bad of ["0", "", "-1", "1.0001", "abc"]) expect(isValidQuantity(bad)).toBe(false);
  });

  it("totals the cart with the shared calculation, ignoring half-typed quantities", () => {
    let cart = addItem(addItem([], milo), sugar);
    expect(cartTotals(cart, "100", "GHS")).toMatchObject({ total: "53.00", change: "47.00" });
    cart = setQuantity(cart, "v2", "");
    expect(cartTotals(cart, "", "GHS")).toMatchObject({ total: "35.00", change: "0.00" });
  });

  it("warns when selling more than recorded stock, but not for untracked items", () => {
    expect(stockWarning({ item: milo, quantity: "3" })).toBeNull();
    // Not counted (doc 27 §5.7): an old figure left on the device is ignored.
    expect(stockWarning({ item: { ...milo, track_stock: false }, quantity: "4" })).toBeNull();
    expect(stockWarning({ item: milo, quantity: "4" })).toBe("Only 3 in stock on record");
    expect(stockWarning({ item: { ...milo, on_hand: "0.000" }, quantity: "1" })).toBe(
      "None in stock on record",
    );
    expect(stockWarning({ item: sugar, quantity: "99" })).toBeNull(); // unknown stock
    expect(stockWarning({ item: service, quantity: "99" })).toBeNull();
  });

  it("suggests likely cash amounts above the total", () => {
    expect(suggestedCash("37.50", "GHS")).toEqual(["38.00", "40.00", "50.00"]);
    expect(suggestedCash("40.00", "GHS")).toEqual(["50.00", "100.00", "200.00"]); // exact has its own button
    expect(suggestedCash("0.00", "GHS")).toEqual([]);
  });

  it("shows amounts due and quantities exactly", () => {
    expect(amountDue("35.00", "20.00", "GHS")).toBe("15.00");
    expect(amountDue("35.00", "50.00", "GHS")).toBe("0.00");
    expect(amountDue("0.30", "0.10", "GHS")).toBe("0.20"); // 0.3 - 0.1 in floats is 0.19999…
    expect(formatQuantity("24.000")).toBe("24");
    expect(formatQuantity("0.250")).toBe("0.25");
    expect(isOutOfStock("0.000")).toBe(true);
    expect(isOutOfStock(null)).toBe(false);
  });

  it("applies line and sale discounts, and reports one that does not fit (step 4.3)", () => {
    let cart = addItem(addItem([], milo), sugar);
    cart = setLineDiscount(cart, milo.variant_id, { type: "percent", value: "10" });
    const totals = cartTotals(cart, "50", "GHS", { type: "amount", value: "1.00" });
    expect(totals).toMatchObject({ subtotal: "53.00", discount_total: "4.50", total: "48.50", change: "1.50" });
    expect(totals.discount_error).toBeNull();

    cart = setLineDiscount(cart, milo.variant_id, { type: "amount", value: "40" });
    const broken = cartTotals(cart, "0", "GHS");
    expect(broken.discount_error).toMatchObject({ code: "discount_too_large", lineNo: 1 });
    expect(broken.total).toBe("53.00"); // shown without the bad discount until it is fixed
    expect(cartTotals(setLineDiscount(cart, milo.variant_id, null), "0", "GHS").total).toBe("53.00");
  });

  it("reads what the cashier typed as a discount", () => {
    expect(parseDiscount("percent", "10", "GHS")).toEqual({ type: "percent", value: "10" });
    expect(parseDiscount("percent", "12.5%", "GHS")).toEqual({ type: "percent", value: "12.5" });
    expect(parseDiscount("amount", "2.5", "GHS")).toEqual({ type: "amount", value: "2.50" });
    expect(parseDiscount("amount", "", "GHS")).toBeNull();
    expect(parseDiscount("percent", "0", "GHS")).toBeNull();
    expect(parseDiscount("percent", "101", "GHS")).toHaveProperty("error");
    expect(parseDiscount("amount", "1.005", "GHS")).toHaveProperty("error");
    expect(discountLabel({ type: "percent", value: "12.50" }, "GHS")).toBe("12.5%");
    expect(discountLabel({ type: "amount", value: "2" }, "GHS")).toBe("GHS 2.00");
  });

  it("knows when a discount is above the seller's limit", () => {
    expect(discountOverLimit({ max_discount_percent: "5.00" }, "5")).toBe(false);
    expect(discountOverLimit({ max_discount_percent: "5.01" }, "5")).toBe(true);
    expect(discountOverLimit({ max_discount_percent: "90.00" }, null)).toBe(false);
  });
});

describe("stock left on a product card", () => {
  it("is low at the line and below, out at nothing or less", () => {
    expect(LOW_STOCK_AT).toBe(5);
    expect(stockLevel("24.000")).toBe("ok");
    expect(stockLevel("5.001")).toBe("ok");
    expect(stockLevel("5.000")).toBe("low");
    expect(stockLevel("0.250")).toBe("low");
    expect(stockLevel("0.000")).toBe("out");
    expect(stockLevel("-1.000")).toBe("out");
  });

  it("says nothing when the stock is not known", () => {
    expect(stockLevel(null)).toBeNull();
  });
});
