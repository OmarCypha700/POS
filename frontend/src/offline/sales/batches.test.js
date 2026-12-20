import { describe, expect, it } from "vitest";

import { businessDate, planBatches } from "./batches";

const row = (batch_id, expiry_date, on_hand) => ({ batch_id, number: batch_id, expiry_date, on_hand });
const today = "2026-12-20";
const plan = (rows, quantity, more = {}) => planBatches(rows, { quantity, today, ...more });
const taken = (result) => result.parts.map((p) => [p.batch_id, p.quantity]);

describe("picking batches", () => {
  const rows = [row("LATE", "2027-09-30", "10"), row("SOON", "2027-01-15", "4"), row("OLD", "2026-12-19", "7")];

  it("takes the earliest expiry first, splits, and never takes an expired batch", () => {
    expect(taken(plan(rows, "6", { onHand: "21" }))).toEqual([["SOON", "4"], ["LATE", "2"]]);
  });

  it("takes the cashier's choice first", () => {
    expect(taken(plan(rows, "3", { onHand: "21", chosen: "LATE" }))).toEqual([["LATE", "3"]]);
  });

  it("can sell on the last day", () => {
    expect(taken(plan([row("A", today, "1")], "1", { onHand: "1" }))).toEqual([["A", "1"]]);
  });

  it("blocks only when expired stock is all there is", () => {
    const old = [row("OLD", "2026-12-19", "7")];
    expect(plan(old, "1", { onHand: "7" }).blocked).toBe(true);
    expect(plan(old, "1", { onHand: "9" }).blocked).toBe(false); // two not in a batch
  });

  it("still sells when the till knows of less than is asked for", () => {
    const result = plan([row("A", "2027-01-01", "1")], "5", { onHand: "1" });
    expect(result.blocked).toBe(false);
    expect(taken(result)).toEqual([["A", "1"]]);
    expect(plan([], "5", { onHand: "0" })).toEqual({ parts: [], blocked: false });
  });

  it("uses the business's own day", () => {
    const lateEvening = new Date("2026-12-20T23:30:00Z");
    expect(businessDate("Africa/Accra", lateEvening)).toBe("2026-12-20");
    expect(businessDate("Africa/Nairobi", lateEvening)).toBe("2026-12-21");
  });
});
