import { readFileSync } from "node:fs";
import { fileURLToPath } from "node:url";

import { describe, expect, it } from "vitest";

import { cashDifference, expectedCash } from "./shift";

// The same file backend/tests/test_shifts.py runs (ADR-043).
const vectors = JSON.parse(
  readFileSync(
    fileURLToPath(new URL("../../../contracts/test-vectors/shift-cash.json", import.meta.url)),
    "utf8",
  ),
);

describe("expected cash matches the shared golden vectors", () => {
  it.each(vectors.cases.map((c) => [c.name, c]))("%s", (_name, c) => {
    expect(expectedCash(c)).toEqual(c.expected);
  });

  it.each(vectors.differences.map((c) => [c.name, c]))("difference: %s", (_name, c) => {
    expect(cashDifference(c)).toBe(c.difference);
  });

  it("refuses an unknown movement kind", () => {
    expect(() =>
      expectedCash({
        currency: "GHS", opening_float: "0", sales: [], payments: [], expenses: [],
        movements: [{ kind: "refund", amount: "1" }],
      }),
    ).toThrow(/unknown cash movement kind/);
  });
});
