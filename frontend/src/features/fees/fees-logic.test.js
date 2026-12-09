import { describe, expect, it } from "vitest";

import { describeSchedule, estimateBody, parsePercent, scheduleBody, scheduleState, wayLabel } from "./fees-logic";

// Every rate here is a made-up example, not any provider's fee.
const FORM = {
  provider: "",
  method: "card",
  rate: "2",
  fixed: "0.50",
  cap: "5",
  minimum: "",
  from: "2026-12-01",
  to: "",
  source: "Example only",
  checkedOn: "2026-12-01",
  note: "",
};

describe("fee schedules", () => {
  it("reads percentages under 100 with up to 4 places", () => {
    expect(parsePercent("1.5")).toBe(15000);
    expect(parsePercent("0.0125")).toBe(125);
    expect(parsePercent("100")).toBeNull();
    expect(parsePercent("1.23456")).toBeNull();
    expect(parsePercent("-1")).toBeNull();
  });

  it("builds the body and insists on where and when it was checked", () => {
    const { body } = scheduleBody(FORM, "GHS", "2026-12-06");
    expect(body).toMatchObject({ rate_percent: "2", fixed: "0.50", cap: "5.00", minimum: null, effective_to: null });
    expect(scheduleBody({ ...FORM, source: " " }, "GHS", "2026-12-06").problem).toMatch(/where you checked/);
    expect(scheduleBody({ ...FORM, checkedOn: "2026-12-07" }, "GHS", "2026-12-06").problem).toMatch(/future/);
    expect(scheduleBody({ ...FORM, to: "2026-11-30" }, "GHS", "2026-12-06").problem).toMatch(/before/);
    expect(scheduleBody({ ...FORM, cap: "abc" }, "GHS", "2026-12-06").problem).toMatch(/most charged/);
  });

  it("describes a schedule and its way of paying", () => {
    const s = { provider: "", method: "card", rate_percent: "2.0000", fixed: "0.5000", cap: "5.0000", minimum: null };
    expect(describeSchedule(s, "GHS")).toBe("2 % + GHS 0.50, at most GHS 5.00");
    expect(describeSchedule({ ...s, rate_percent: "1.9500", fixed: "0.0000", cap: null, minimum: "1.0000" }, "GHS")).toBe(
      "1.95 %, at least GHS 1.00",
    );
    expect(wayLabel(s)).toBe("Card (recorded at the till)");
    expect(wayLabel({ provider: "", method: "cash" })).toBe("Cash");
    expect(wayLabel({ provider: "fake", method: "momo" }, [{ provider: "fake", name: "Fake" }])).toBe(
      "Mobile money through Fake",
    );
  });

  it("says whether a schedule applies today", () => {
    expect(scheduleState({ effective_from: "2026-01-01", effective_to: null }, "2026-12-06")).toBe("current");
    expect(scheduleState({ effective_from: "2026-01-01", effective_to: "2026-06-30" }, "2026-12-06")).toBe("ended");
    expect(scheduleState({ effective_from: "2027-01-01", effective_to: null }, "2026-12-06")).toBe("later");
  });

  it("checks a typed mix adds up to 100 %", () => {
    const parts = [
      { schedule: "", share: "60" },
      { schedule: "abc", share: "40" },
    ];
    expect(estimateBody("100", parts, "GHS").body).toEqual({
      amount: "100.00",
      mix: [
        { schedule: null, share_percent: "60" },
        { schedule: "abc", share_percent: "40" },
      ],
    });
    expect(estimateBody("100", [{ schedule: "", share: "33.3333" }], "GHS").problem).toMatch(/add up/);
    expect(estimateBody("", parts, "GHS").problem).toMatch(/amount/);
  });
});

describe("a mix with one way of paying (found in step 6.7)", () => {
  it("allows a share of 100 %", () => {
    const { body, problem } = estimateBody("10", [{ schedule: "s1", share: "100" }], "GHS");
    expect(problem).toBeUndefined();
    expect(body.mix).toEqual([{ schedule: "s1", share_percent: "100" }]);
  });
});
