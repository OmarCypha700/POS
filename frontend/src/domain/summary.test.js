import { readFileSync } from "node:fs";
import { fileURLToPath } from "node:url";

import { describe, expect, it } from "vitest";

import { summariseDay } from "./summary";
import { addDays, businessDate, dayBounds } from "./time";

// The same file backend/tests/test_daily_summary.py runs (ADR-043).
const vectors = JSON.parse(
  readFileSync(
    fileURLToPath(new URL("../../../contracts/test-vectors/daily-summary.json", import.meta.url)),
    "utf8",
  ),
);

describe("daily summary matches the shared golden vectors", () => {
  it.each(vectors.cases.map((c) => [c.name, c]))("%s", (_name, c) => {
    expect(summariseDay(c)).toEqual(c.expected);
  });
});

describe("business days", () => {
  it("are calendar days in the business's timezone", () => {
    expect(dayBounds("2026-12-02", "Africa/Accra")).toEqual({
      from: "2026-12-02T00:00:00.000Z",
      to: "2026-12-03T00:00:00.000Z",
    });
    // Same as backend test_day_bounds_follow_the_timezone.
    expect(dayBounds("2026-12-02", "Asia/Tokyo").from).toBe("2026-12-01T15:00:00.000Z");
  });

  it("handle a daylight-saving change (a 23-hour day)", () => {
    const { from, to } = dayBounds("2026-03-08", "America/New_York");
    expect(from).toBe("2026-03-08T05:00:00.000Z");
    expect(to).toBe("2026-03-09T04:00:00.000Z");
  });

  it("say which business day an instant falls on", () => {
    const at = new Date("2026-12-01T16:00:00Z");
    expect(businessDate(at, "Africa/Accra")).toBe("2026-12-01");
    expect(businessDate(at, "Asia/Tokyo")).toBe("2026-12-02");
    expect(addDays("2026-12-31")).toBe("2027-01-01");
    expect(addDays("2026-03-01", -1)).toBe("2026-02-28");
  });
});
