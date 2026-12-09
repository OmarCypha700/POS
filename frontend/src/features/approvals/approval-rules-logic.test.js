import { describe, expect, it } from "vitest";

import { minutesText, ruleChanges, ruleSentence, splitMinutes, toMinutes } from "./approval-rules-logic";

const refund = {
  action: "sales.refund",
  label: "Refunds",
  is_active: true,
  threshold_amount: "0.0000",
  threshold_percent: null,
  grace_minutes: null,
  allow_offline: true,
  offline_possible: true,
  has_percent: false,
  has_grace: false,
  pending_minutes: 10,
  pending_minutes_default: 10,
  approved_minutes: 10,
  approved_minutes_default: 10,
};

describe("approval rules logic", () => {
  it("shows waiting times in the largest whole unit", () => {
    expect(splitMinutes(10080)).toEqual({ value: "7", unit: "days" });
    expect(splitMinutes(120)).toEqual({ value: "2", unit: "hours" });
    expect(splitMinutes(90)).toEqual({ value: "90", unit: "minutes" });
    expect(minutesText(60)).toBe("1 hour");
    expect(minutesText(10)).toBe("10 minutes");
  });

  it("reads a waiting time and keeps it within 1 minute and 30 days", () => {
    expect(toMinutes("2", "hours")).toEqual({ minutes: 120 });
    expect(toMinutes("0", "minutes").error).toBeTruthy();
    expect(toMinutes("31", "days").error).toBeTruthy();
    expect(toMinutes("1.5", "hours").error).toBeTruthy();
  });

  it("says what each rule means", () => {
    expect(ruleSentence(refund, "GHS")).toBe("Every refund needs approval.");
    expect(ruleSentence({ ...refund, threshold_amount: "50" }, "GHS")).toBe("Refunds above GHS 50.00 need approval.");
    expect(ruleSentence({ ...refund, action: "sales.void", label: "Voids", grace_minutes: 5 }, "GHS")).toBe(
      "Every void needs approval, except a cashier voiding their own sale within 5 minutes.",
    );
    expect(ruleSentence({ ...refund, is_active: false }, "GHS")).toBe("Refunds: never need approval.");
    expect(
      ruleSentence(
        { ...refund, action: "inventory.stocktake", threshold_amount: "200", threshold_percent: "10.00" },
        "GHS",
      ),
    ).toBe("A stocktake needs approval when the differences are worth more than GHS 200.00 at cost, or more than 10% of counted items differ.");
  });

  it("sends only what changed, and null to go back to a default waiting time", () => {
    expect(ruleChanges(refund, { is_active: true, threshold: "0", allow_offline: true })).toEqual({});
    expect(
      ruleChanges(refund, { is_active: true, threshold: "50", allow_offline: false, pending_minutes: 30 }),
    ).toEqual({ threshold_amount: "50", allow_offline: false, pending_minutes: 30 });
    expect(ruleChanges({ ...refund, pending_minutes: 30 }, { is_active: true, pending_minutes: 10 })).toEqual({
      pending_minutes: null,
    });
  });
});
