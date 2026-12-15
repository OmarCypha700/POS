import { describe, expect, it } from "vitest";

import { featureRow, shiftsChoice, shiftsValue, suggestion } from "./features-logic";

const feature = (more) => ({
  on: true,
  allowed: true,
  plan_needed: null,
  blockers: [],
  turn_on_first: [],
  ...more,
});

describe("featureRow", () => {
  it("lets an allowed module be switched either way", () => {
    expect(featureRow(feature())).toEqual({ checked: true, disabled: false, note: "" });
    expect(featureRow(feature({ on: false }))).toEqual({ checked: false, disabled: false, note: "" });
  });

  it("names the plan that has a module this one lacks", () => {
    const row = featureRow(feature({ on: false, allowed: false, plan_needed: "Paid Mobile POS" }));
    expect(row).toEqual({
      checked: false,
      disabled: true,
      note: "Included from the Paid Mobile POS plan.",
    });
    expect(featureRow(feature({ on: false, allowed: false })).note).toMatch(/plan doesn't include/);
  });

  it("says why a module cannot be turned off", () => {
    const row = featureRow(feature({ blockers: ["1 customer still owes money."] }));
    expect(row.disabled).toBe(true);
    expect(row.note).toBe("Can't be turned off yet. 1 customer still owes money.");
  });

  it("asks for the module this one needs first", () => {
    const row = featureRow(feature({ on: false, turn_on_first: ["Customers"] }));
    expect(row).toEqual({ checked: false, disabled: true, note: "Turn on Customers first." });
  });
});

describe("till shifts", () => {
  it("keeps the plan's default apart from the owner's choice", () => {
    for (const choice of [null, true, false]) expect(shiftsChoice(shiftsValue(choice))).toBe(choice);
    expect(shiftsValue(null)).toBe("default");
  });
});

describe("suggestion", () => {
  const features = [
    feature({ key: "shifts", on: false }),
    feature({ key: "credit", on: true }),
    feature({ key: "purchasing", on: true, blockers: ["You still owe 1 supplier."] }),
    feature({ key: "expenses", on: false }),
    feature({ key: "labels", on: false, allowed: false }),
  ];

  it("lists what to turn on and off, leaving shifts and the plan alone", () => {
    const found = suggestion(features, ["credit"]);
    expect(found.changes).toEqual({ credit: false, expenses: true });
    expect(found.kept).toEqual([]);
  });

  it("leaves out what can't be turned off now, so the rest still applies", () => {
    const found = suggestion(features, ["purchasing", "credit", "expenses"]);
    expect(found.changes).toEqual({ credit: false });
    expect(found.kept.map((f) => f.key)).toEqual(["purchasing"]);
  });
});
