import { describe, expect, it } from "vitest";

import { changeIds, marginText, mixRows, runActions, runBody } from "./pricing-logic";

const FORM = { scope: "all", strategy: "keep_profit", rounding: "0.10", categories: [] };
const ROWS = [
  { label: "Card", schedule: "s1", share: "50" },
  { label: "Cash", schedule: null, share: "50" },
];

describe("pricing assistant (step 6.7)", () => {
  it("starts from the real payment mix, or all cash when there were no sales", () => {
    expect(mixRows({ lines: [] })).toEqual([{ key: "cash", label: "Cash", schedule: null, share: "100" }]);
    const rows = mixRows({
      lines: [{ provider: "", method: "card", label: "Card", schedule: "s1", share_percent: "83.33" }],
    });
    expect(rows[0]).toMatchObject({ label: "Card", schedule: "s1", share: "83.33" });
  });

  it("builds the run from the form", () => {
    const { body } = runBody({ ...FORM, minMargin: "20", maxIncrease: "10" }, ROWS);
    expect(body).toMatchObject({
      strategy: "keep_profit",
      all_products: true,
      rounding: "0.10",
      min_margin_percent: "20",
      max_increase_percent: "10",
    });
    expect(body.mix).toEqual([
      { schedule: "s1", share_percent: "50", label: "Card" },
      { schedule: null, share_percent: "50", label: "Cash" },
    ]);
    expect(body.target_margin_percent).toBeUndefined();
  });

  it("says what is missing", () => {
    expect(runBody({ ...FORM, scope: "categories" }, ROWS).problem).toMatch(/category/);
    expect(runBody({ ...FORM, strategy: "change_percent", change: "" }, ROWS).problem).toMatch(/% change/);
    expect(runBody(FORM, [{ label: "Card", schedule: "s1", share: "60" }]).problem).toMatch(/100 %/);
    expect(runBody({ ...FORM, minMargin: "abc" }, ROWS).problem).toMatch(/minimum margin/);
    const { body } = runBody({ ...FORM, strategy: "change_percent", change: "-3" }, ROWS);
    expect(body.change_percent).toBe("-3");
  });

  it("never offers approval to the person who ran it", () => {
    const run = { status: "waiting_approval", ran_by: "m1", counts: { change: 2 } };
    const gm = { permissions: ["pricing.price_change.approve", "pricing.recommendation.run"] };
    expect(runActions(run, { ...gm, membershipId: "m1" })).toEqual(["apply", "withdraw"]);
    expect(runActions(run, { ...gm, membershipId: "m2" })).toEqual(["approve", "decline", "apply", "withdraw"]);
    const ready = { ...run, status: "ready" };
    expect(runActions(ready, { permissions: ["pricing.recommendation.run"], membershipId: "m1" })).toEqual(["ask"]);
    expect(runActions({ ...ready, counts: { change: 0 } }, { permissions: ["pricing.recommendation.run"] })).toEqual([]);
  });

  it("lists the suggested changes and shows margins after fees", () => {
    const run = { lines: [{ id: "a", status: "change" }, { id: "b", status: "left_out" }] };
    expect(changeIds(run)).toEqual(["a"]);
    expect(marginText({ margin_before: "29.00", margin_after: "30.37" })).toBe("29.00 % → 30.37 %");
    expect(marginText({ margin_before: null })).toBe("");
  });
});
