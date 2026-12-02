import { readFileSync } from "node:fs";
import { fileURLToPath } from "node:url";

import { describe, expect, it } from "vitest";

import { formatAmount, parseAmount } from "./money";
import { allocateTenders, computeTotals, isFullyPaid } from "./sale";

// The same file backend/tests/test_sale_vectors.py runs (ADR-043).
const vectors = JSON.parse(
  readFileSync(
    fileURLToPath(new URL("../../../contracts/test-vectors/sale-totals.json", import.meta.url)),
    "utf8",
  ),
);

describe("sale totals match the shared golden vectors", () => {
  it.each(vectors.cases.map((c) => [c.name, c]))("%s", (_name, c) => {
    expect(computeTotals(c.lines, c.tendered, c.currency)).toEqual(c.expected);
  });
});

describe("split payments match the shared golden vectors", () => {
  it.each(vectors.tender_cases.map((c) => [c.name, c]))("%s", (_name, c) => {
    expect(allocateTenders(c.total, c.tenders, c.currency)).toEqual(c.expected);
  });
});

describe("money helpers", () => {
  it("formats at currency precision", () => {
    expect(formatAmount("35", "GHS")).toBe("35.00");
    expect(formatAmount("0.005", "GHS")).toBe("0.01");
    expect(formatAmount("499.5", "XOF")).toBe("500");
  });

  it("parses cash input and refuses too many decimals", () => {
    expect(parseAmount("50", "GHS")).toBe("50.00");
    expect(parseAmount("1,250.5", "GHS")).toBe("1250.50");
    expect(parseAmount("1.005", "GHS")).toBeNull();
    expect(parseAmount("-1", "GHS")).toBeNull();
    expect(parseAmount("abc", "GHS")).toBeNull();
  });

  it("knows when a sale is fully paid", () => {
    expect(isFullyPaid("35.00", "35.00")).toBe(true);
    expect(isFullyPaid("35.00", "34.99")).toBe(false);
  });
});
