import { describe, expect, it } from "vitest";

import { cashNeedsShift } from "./shift-rule";

const ON = { shifts_on: true, require_shift_for_cash: true };
const cash = [{ method: "cash", amount: "10.00" }];

describe("cashNeedsShift", () => {
  it("holds a cash sale when no shift is open", () => {
    expect(cashNeedsShift(ON, false, cash)).toBe(true);
    expect(cashNeedsShift(ON, false, [{ method: "momo" }, ...cash])).toBe(true);
  });
  it("lets a sale through once a shift is open", () => {
    expect(cashNeedsShift(ON, true, cash)).toBe(false);
  });
  it("never holds card, mobile money or credit sales", () => {
    expect(cashNeedsShift(ON, false, [{ method: "momo" }, { method: "card" }, { method: "credit" }])).toBe(false);
  });
  it("does nothing when shifts or the rule are off, or the setting is not known yet", () => {
    expect(cashNeedsShift({ ...ON, shifts_on: false }, false, cash)).toBe(false);
    expect(cashNeedsShift({ ...ON, require_shift_for_cash: false }, false, cash)).toBe(false);
    expect(cashNeedsShift({ shifts_on: true }, false, cash)).toBe(false);
    expect(cashNeedsShift(null, false, cash)).toBe(false);
  });
});
