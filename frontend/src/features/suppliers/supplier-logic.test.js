import { describe, expect, it } from "vitest";

import { balanceText, cleanLines, linesTotal, rowsFromOrder } from "./supplier-logic";

describe("cleanLines", () => {
  it("needs a quantity and, for goods received, a cost", () => {
    expect(cleanLines([{ variant: "v", name: "Rice", quantity: "" }], { needCost: false })).toEqual({
      error: "Type how many Rice.",
    });
    expect(cleanLines([{ variant: "v", name: "Rice", quantity: "2" }], { needCost: true })).toEqual({
      error: "Type the cost of Rice.",
    });
    expect(cleanLines([], { needCost: false })).toEqual({ error: "Add at least one product." });
  });

  it("keeps the agreed cost when receiving against an order", () => {
    const rows = [{ variant: "v", name: "Rice", quantity: "4", unit_cost: "", costFromOrder: true }];
    expect(cleanLines(rows, { needCost: true })).toEqual({ lines: [{ variant: "v", quantity: "4" }] });
  });

  it("sends a typed cost", () => {
    const rows = [{ variant: "v", name: "Oil", quantity: "1.5", unit_cost: "30" }];
    expect(cleanLines(rows, { needCost: true }).lines).toEqual([
      { variant: "v", quantity: "1.5", unit_cost: "30" },
    ]);
    expect(cleanLines([{ ...rows[0], unit_cost: "x" }], { needCost: true }).error).toMatch(/not a number/);
  });
});

describe("linesTotal", () => {
  it("adds quantity x cost, using the agreed cost when none is typed", () => {
    expect(
      linesTotal([
        { quantity: "10", unit_cost: "45.5" },
        { quantity: "4", unit_cost: "", agreed_cost: "30.0000" },
        { quantity: "3" },
      ]),
    ).toBe("575.00");
    expect(linesTotal([{ quantity: "3", unit_cost: "0.333" }])).toBe("1.00");
  });
});

describe("rowsFromOrder", () => {
  it("offers only what is still expected", () => {
    const order = {
      lines: [
        { variant: "a", product_name: "Rice", variant_name: "", quantity_outstanding: "4.000", unit_cost: "48.0000" },
        { variant: "b", product_name: "Oil", variant_name: "1L", quantity_outstanding: "0.000", unit_cost: null },
      ],
    };
    expect(rowsFromOrder(order)).toEqual([
      { variant: "a", name: "Rice", quantity: "4", unit_cost: "", agreed_cost: "48.0000", costFromOrder: true },
    ]);
  });
});

describe("balanceText", () => {
  it("says who owes whom", () => {
    expect(balanceText("300.0000", "GHS")).toBe("You owe GHS 300.00");
    expect(balanceText("-20", "GHS")).toBe("They owe you GHS 20.00");
    expect(balanceText("0.0000", "GHS")).toBe("Nothing owed");
  });
});
