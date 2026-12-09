import { describe, expect, it } from "vitest";

import { differenceText, filterSheet, receivePlan, transferLines } from "./stock-logic";

describe("receivePlan", () => {
  const lines = [
    { id: "a", quantity_sent: "5.000" },
    { id: "b", quantity_sent: "2.000" },
  ];

  it("treats blank lines as arriving in full and sends only differences", () => {
    expect(receivePlan(lines, {})).toEqual({ lines: [], short: [], over: [], invalid: [] });
    expect(receivePlan(lines, { a: "5", b: "" }).lines).toEqual([]);
  });

  it("finds shortfalls, over-receipts and bad numbers", () => {
    const plan = receivePlan(lines, { a: "4", b: "3" });
    expect(plan.short).toEqual(["a"]);
    expect(plan.over).toEqual(["b"]);
    expect(plan.lines).toEqual([
      { line: "a", quantity_received: "4" },
      { line: "b", quantity_received: "3" },
    ]);
    expect(receivePlan(lines, { a: "x", b: "-1" }).invalid).toEqual(["a", "b"]);
  });
});

describe("transferLines", () => {
  it("merges the same product and drops empty rows", () => {
    expect(
      transferLines([
        { variant: "v1", quantity: "2" },
        { variant: "v1", quantity: "1.5" },
        { variant: "v2", quantity: "" },
        { variant: "", quantity: "4" },
        { variant: "v3", quantity: "0" },
      ]),
    ).toEqual([{ variant: "v1", quantity: "3.5" }]);
  });
});

describe("differenceText", () => {
  it("signs the difference and hides trailing zeros", () => {
    expect(differenceText({ counted: "12.000", expected: "10.000" })).toBe("+2");
    expect(differenceText({ counted: "8.500", expected: "10.000" })).toBe("-1.5");
    expect(differenceText({ counted: "10.000", expected: "10.000" })).toBe("0");
    expect(differenceText({ counted: null, expected: null })).toBe("");
  });
});

describe("filterSheet", () => {
  const sheet = [
    { product_name: "Rice", variant_name: "", sku: "RICE", counted: "1" },
    { product_name: "Soap", variant_name: "Large", sku: null, counted: null },
  ];
  it("searches names and SKUs and can put uncounted lines first", () => {
    expect(filterSheet(sheet, "large").map((l) => l.product_name)).toEqual(["Soap"]);
    expect(filterSheet(sheet, "", { uncountedFirst: true }).map((l) => l.product_name)).toEqual([
      "Soap",
      "Rice",
    ]);
  });
});
