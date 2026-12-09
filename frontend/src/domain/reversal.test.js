import { readFileSync } from "node:fs";
import { fileURLToPath } from "node:url";

import { describe, expect, it } from "vitest";

import {
  needsApproval, paidByMethod, proposeRefunds, refundCheck, returnAmounts, ReturnError,
} from "./reversal";

// The same file backend/tests/test_sale_vectors.py runs (ADR-043).
const vectors = JSON.parse(
  readFileSync(
    fileURLToPath(new URL("../../../contracts/test-vectors/reversals.json", import.meta.url)),
    "utf8",
  ),
);

describe("returns match the shared golden vectors", () => {
  it.each(vectors.return_cases.map((c) => [c.name, c]))("%s", (_name, c) => {
    expect(returnAmounts(c.lines, c.already, c.items, c.currency)).toEqual(c.expected);
  });
  it.each(vectors.return_error_cases.map((c) => [c.name, c]))("refuses: %s", (_name, c) => {
    let caught = null;
    try {
      returnAmounts(c.lines, c.already, c.items, c.currency);
    } catch (error) {
      caught = error;
    }
    expect(caught).toBeInstanceOf(ReturnError);
    expect(caught.code).toBe(c.error);
  });
  it.each(vectors.refund_cases.map((c) => [c.name, c]))("refunds: %s", (_name, c) => {
    const paid = paidByMethod(c.tenders, c.currency);
    expect(paid).toEqual(c.expected.paid);
    expect(refundCheck(paid, c.refunded_before, c.refunds, c.currency)).toEqual({
      remaining: c.expected.remaining,
      over: c.expected.over,
    });
  });
});

const remaining = { cash: "35.00", momo: "15.00", card: "0.00", bank_transfer: "0.00", credit: "0.00" };

describe("the till's suggested refund (D6)", () => {
  it("goes back the way it was paid, MoMo before cash", () => {
    expect(proposeRefunds({ amount: "40.00", remaining, currency: "GHS" })).toEqual([
      { method: "momo", amount: "15.00" },
      { method: "cash", amount: "25.00" },
    ]);
  });
  it("can be all cash", () => {
    expect(proposeRefunds({ amount: "40.00", remaining, currency: "GHS", allCash: true })).toEqual([
      { method: "cash", amount: "40.00" },
    ]);
  });
  it("takes a credit sale's items off the debt first, but not more than is still owed", () => {
    const credit = { ...remaining, momo: "0.00", credit: "50.00" };
    expect(proposeRefunds({ amount: "35.00", remaining: credit, currency: "GHS", customerOwes: "20.00" })).toEqual([
      { method: "credit", amount: "20.00" },
      { method: "cash", amount: "15.00" },
    ]);
    expect(proposeRefunds({ amount: "35.00", remaining: credit, currency: "GHS", customerOwes: "-5.00" })).toEqual([
      { method: "cash", amount: "35.00" },
    ]);
    expect(proposeRefunds({ amount: "35.00", remaining: credit, currency: "GHS", allCash: true })).toEqual([
      { method: "credit", amount: "35.00" },
    ]);
  });
  it("gives nothing for items worth nothing", () => {
    expect(proposeRefunds({ amount: "0.00", remaining, currency: "GHS" })).toEqual([]);
  });
});

const rules = {
  "sales.void": { is_active: true, threshold_amount: "0.00", grace_minutes: 5 },
  "sales.refund": { is_active: true, threshold_amount: "50.00", grace_minutes: null },
};

describe("when a void or refund needs approval (D4)", () => {
  it("every void, except the cashier's own sale within the grace minutes", () => {
    expect(needsApproval({ rules, action: "sales.void", amount: "10.00", ownMinutesAgo: 4 })).toBe(false);
    expect(needsApproval({ rules, action: "sales.void", amount: "10.00", ownMinutesAgo: 6 })).toBe(true);
    expect(needsApproval({ rules, action: "sales.void", amount: "10.00" })).toBe(true);
  });
  it("refunds above the threshold only", () => {
    expect(needsApproval({ rules, action: "sales.refund", amount: "50.00" })).toBe(false);
    expect(needsApproval({ rules, action: "sales.refund", amount: "50.01" })).toBe(true);
  });
  it("not for someone who may approve, nor with the rule off", () => {
    const permissions = ["approvals.request.approve"];
    expect(needsApproval({ rules, permissions, action: "sales.refund", amount: "99" })).toBe(false);
    const off = { ...rules, "sales.refund": { ...rules["sales.refund"], is_active: false } };
    expect(needsApproval({ rules: off, action: "sales.refund", amount: "99" })).toBe(false);
  });
  it("always, when the till has no rules cached", () => {
    expect(needsApproval({ rules: undefined, action: "sales.void", amount: "1", ownMinutesAgo: 0 })).toBe(true);
  });
});
