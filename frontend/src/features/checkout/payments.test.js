import { describe, expect, it } from "vitest";

import {
  addConfirmedPayment,
  addPayment,
  canSplit,
  changeMethod,
  hasConfirmedPayment,
  initialPayments,
  paymentSummary,
  removePayment,
  updatePayment,
} from "./payments";

describe("payment panel", () => {
  it("starts with one empty cash row that cannot complete yet", () => {
    const rows = initialPayments();
    expect(rows).toHaveLength(1);
    expect(rows[0].method).toBe("cash");
    expect(paymentSummary("35.00", rows, "GHS")).toMatchObject({ canComplete: false, due: "35.00" });
  });

  it("cash with change", () => {
    const [row] = initialPayments();
    const rows = updatePayment([row], row.key, { amount: "50" });
    const s = paymentSummary("35.00", rows, "GHS");
    expect(s).toMatchObject({ canComplete: true, due: "0.00" });
    expect(s.allocation.change).toBe("15.00");
  });

  it("switching to MoMo fills in the amount owed", () => {
    const [row] = initialPayments();
    const rows = changeMethod([row], row.key, "momo", "35.00", "GHS");
    expect(rows[0]).toMatchObject({ method: "momo", amount: "35.00" });
    expect(paymentSummary("35.00", rows, "GHS").canComplete).toBe(true);
  });

  it("splitting adds a row for what is still owed, in a method not used yet", () => {
    const [row] = initialPayments();
    let rows = changeMethod([row], row.key, "momo", "35.00", "GHS");
    rows = updatePayment(rows, rows[0].key, { amount: "20" });
    rows = addPayment(rows, "35.00", "GHS");
    expect(rows[1]).toMatchObject({ method: "cash", amount: "15.00" });
    expect(paymentSummary("35.00", rows, "GHS")).toMatchObject({ canComplete: true, due: "0.00" });
  });

  it("refuses card above the total, because only cash gives change", () => {
    const [row] = initialPayments();
    const rows = updatePayment([{ ...row, method: "card" }], row.key, { amount: "40" });
    const s = paymentSummary("35.00", rows, "GHS");
    expect(s.canComplete).toBe(false);
    expect(s.problem).toMatch(/Only cash gives change/);
  });

  it("flags an invalid amount", () => {
    const [row] = initialPayments();
    const s = paymentSummary("35.00", updatePayment([row], row.key, { amount: "3.555" }), "GHS");
    expect(s).toMatchObject({ canComplete: false, invalid: true });
  });

  it("removing the last row leaves a fresh cash row", () => {
    const [row] = initialPayments();
    const rows = removePayment([row], row.key);
    expect(rows).toHaveLength(1);
    expect(rows[0].key).not.toBe(row.key);
  });

  it("switching back to cash clears the reference", () => {
    const [row] = initialPayments();
    let rows = changeMethod([row], row.key, "momo", "35.00", "GHS");
    rows = updatePayment(rows, row.key, { reference: "ABC" });
    rows = changeMethod(rows, row.key, "cash", "35.00", "GHS");
    expect(rows[0]).toMatchObject({ method: "cash", amount: "35.00", reference: "" });
  });
});

describe("credit in the payment panel (step 3.3)", () => {
  const credit = (amount) => [{ key: "c", method: "credit", amount, reference: "" }];

  it("needs a customer before an amount on credit can complete", () => {
    const without = paymentSummary("70.00", credit("70"), "GHS");
    expect(without).toMatchObject({ canComplete: false, credit: "70.00" });
    expect(without.problem).toMatch(/Choose the customer/);
    const withCustomer = paymentSummary("70.00", credit("70"), "GHS", { customer: { id: "x" } });
    expect(withCustomer).toMatchObject({ canComplete: true, problem: null, credit: "70.00" });
  });

  it("never puts more on credit than the total", () => {
    const s = paymentSummary("70.00", credit("80"), "GHS", { customer: { id: "x" } });
    expect(s.canComplete).toBe(false);
    expect(s.problem).toMatch(/Credit, mobile money/);
  });

  it("part cash, part credit; switching to credit fills what is still owed and drops the reference", () => {
    let rows = [{ key: "a", method: "cash", amount: "20", reference: "" }, { key: "b", method: "momo", amount: "", reference: "R1" }];
    rows = changeMethod(rows, "b", "credit", "70.00", "GHS");
    expect(rows[1]).toMatchObject({ method: "credit", amount: "50.00", reference: "" });
    const s = paymentSummary("70.00", rows, "GHS", { customer: { id: "x" } });
    expect(s).toMatchObject({ canComplete: true, credit: "50.00" });
    expect(s.allocation.change).toBe("0.00");
  });
});

describe("a payment the provider confirmed (step 6.3)", () => {
  const CONFIRMED = { key: "v1", method: "momo", amount: "20.00", reference: "acp_1", payment_attempt_id: "a1", verified: true };

  it("goes first, drops empty rows, and cannot be changed or removed", () => {
    const start = initialPayments();
    const rows = addConfirmedPayment(start, CONFIRMED);
    expect(rows).toEqual([CONFIRMED]);
    expect(hasConfirmedPayment(rows)).toBe(true);
    expect(updatePayment(rows, "v1", { amount: "99" })[0].amount).toBe("20.00");
    expect(removePayment(rows, "v1")).toEqual([CONFIRMED]);
  });

  it("splits with cash for the rest", () => {
    const cash = addPayment(addConfirmedPayment(initialPayments(), CONFIRMED), "35.00", "GHS");
    const rows = updatePayment(cash, cash[1].key, { amount: "20" });
    const summary = paymentSummary("35.00", rows, "GHS");
    expect(summary.canComplete).toBe(true);
    expect(summary.entries[0]).toMatchObject({ method: "momo", payment_attempt_id: "a1" });
  });
});

describe("splitting a payment", () => {
  it("is offered only when there is something to pay for", () => {
    expect(canSplit(0, "0.00")).toBe(false);
    expect(canSplit(1, "0.00")).toBe(false); // discounted to nothing
    expect(canSplit(1, "12.50")).toBe(true);
  });
});
