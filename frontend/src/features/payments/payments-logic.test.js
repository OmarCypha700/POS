import { describe, expect, it } from "vitest";

import { allowedReports, PAYMENT_REPORTS, reportUrl } from "@/features/reports/report-logic";

import {
  allowedActions,
  attachProblem,
  closeProblem,
  fetchSummary,
  receiptLookupUrl,
  refundProblem,
  settlementRange,
} from "./payments-logic";

describe("payments page", () => {
  it("is for people who may view payments", () => {
    expect(allowedReports(["payments.reconciliation.view"], PAYMENT_REPORTS)).toHaveLength(9);
    expect(allowedReports(["reporting.sales.view"], PAYMENT_REPORTS)).toEqual([]);
  });

  it("asks the payments reports, and Still waiting without dates", () => {
    const waiting = PAYMENT_REPORTS.find((r) => r.key === "waiting");
    expect(reportUrl(waiting, { from: "2026-12-01", to: "2026-12-06" })).toBe("/api/v1/reports/payments/waiting?");
    const notUsed = PAYMENT_REPORTS.find((r) => r.key === "not-used");
    expect(reportUrl(notUsed, { from: "2026-12-01", to: "2026-12-06", download: true })).toBe(
      "/api/v1/reports/payments/not-used?from=2026-12-01&to=2026-12-06&download=csv",
    );
  });

  it("needs a receipt and a reason to attach", () => {
    expect(attachProblem({ receipt: " ", reason: "x" })).toMatch(/receipt/);
    expect(attachProblem({ receipt: "T1-0007", reason: "  " })).toMatch(/why/);
    expect(attachProblem({ receipt: "T1-0007", reason: "Paid by prompt" })).toBe("");
    expect(receiptLookupUrl(" T1-0007 ")).toBe("/api/v1/sales?receipt_no=T1-0007");
  });

  it("fetches settlements up to the day after the period", () => {
    expect(settlementRange("2026-11-30", "2026-11-30")).toEqual({ date_from: "2026-11-30", date_to: "2026-12-01" });
  });

  it("sums up a fetch in one line", () => {
    expect(fetchSummary({ new: 1, changed: 0, unchanged: 2, errors: [] })).toBe("Settlements: 1 new, 2 unchanged.");
    expect(fetchSummary({ new: 0, changed: 0, unchanged: 0, errors: ["Fake: its keys cannot be read."] })).toBe(
      "No settlements in those dates. Fake: its keys cannot be read.",
    );
  });
});

describe("refunds through the provider on the Payments page (step 6.4)", () => {
  it("shows refund buttons only to people who may manage refunds", () => {
    const row = ["attach", "refund"];
    expect(allowedActions(row, ["payments.payment.attach"])).toEqual(["attach"]);
    expect(allowedActions(row, ["payments.refund.manage"])).toEqual(["refund"]);
    expect(allowedActions(["approve", "close", "check_refund"], [])).toEqual(["check_refund"]);
  });

  it("checks the amount and reason before refunding", () => {
    expect(refundProblem({ amount: "", reason: "x" }, "50.00")).toMatch(/amount/);
    expect(refundProblem({ amount: "0", reason: "x" }, "50.00")).toMatch(/amount/);
    expect(refundProblem({ amount: "60", reason: "x" }, "50.00")).toMatch(/At most 50.00/);
    expect(refundProblem({ amount: "20.50", reason: " " }, "50.00")).toMatch(/why/);
    expect(refundProblem({ amount: "20.50", reason: "Paid twice" }, "50.00")).toBe("");
  });

  it("needs a note to close a refund", () => {
    expect(closeProblem(" ")).not.toBe("");
    expect(closeProblem("Gave cash back")).toBe("");
  });
});
