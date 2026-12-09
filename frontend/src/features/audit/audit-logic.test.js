import { describe, expect, it } from "vitest";

import { auditQuery, changeLine, dayBound, filtersFromSearch, followingText, groupByDay, trailHref } from "./audit-logic";

describe("audit log logic", () => {
  it("makes links to a record's or a person's trail and reads them back", () => {
    const href = trailHref({ targetType: ["product", "variant"], targetId: ["p1", "v1", null], label: "Milo 400g" });
    expect(href).toBe("/audit/?target_type=product%2Cvariant&target_id=p1%2Cv1&label=Milo+400g");
    expect(filtersFromSearch(href.split("?")[1])).toEqual({
      target_type: "product,variant",
      target_id: "p1,v1",
      label: "Milo 400g",
    });
    expect(filtersFromSearch("?actor=m1&nonsense=1")).toEqual({ actor: "m1" });
  });

  it("asks only for the filters that are set, with whole local days", () => {
    expect(auditQuery({})).toBe("page_size=50");
    const query = new URLSearchParams(auditQuery({ from: "2026-12-01", to: "2026-12-05", area: "sales", actor: "" }));
    expect(query.get("area")).toBe("sales");
    expect(query.has("actor")).toBe(false);
    expect(new Date(query.get("from")).getDate()).toBe(1);
    expect(new Date(query.get("to")).getHours()).toBe(23);
    expect(dayBound("5 Dec", false)).toBe("");
  });

  it("groups events by day, keeping their order", () => {
    const days = groupByDay(
      [
        { id: 3, occurred_at: "2026-12-05T15:00:00" },
        { id: 2, occurred_at: "2026-12-05T09:00:00" },
        { id: 1, occurred_at: "2026-12-04T09:00:00" },
      ],
      "en-GB",
    );
    expect(days.map((d) => d.events.map((e) => e.id))).toEqual([[3, 2], [1]]);
    expect(days[0].day).toMatch(/Saturday,? 5 December 2026/);
  });

  it("says what changed in words", () => {
    expect(changeLine({ label: "Name", before: "Main branch", after: "Accra" })).toBe("Name: Main branch → Accra");
    expect(changeLine({ label: "Price", before: null, after: "GHS 8.00" })).toBe("Price: GHS 8.00");
    expect(changeLine({ label: "Name", before: "Senior cashier", after: null })).toBe("Name: was Senior cashier");
    expect(followingText({ actor: "m1" }, { people: { m1: "Kojo" } })).toBe("What Kojo did");
    expect(followingText({ label: "Sale T-000004", target_type: "sale" })).toBe("Sale T-000004");
    expect(followingText({})).toBe(null);
  });
});

describe("audit download period", () => {
  it("needs both days, in order, at most a year apart", async () => {
    const { downloadPeriodProblem, exportQuery, isoDay } = await import("./audit-logic");
    expect(isoDay(new Date(2026, 11, 5))).toBe("2026-12-05");
    expect(downloadPeriodProblem("", "2026-12-05")).toBeTruthy();
    expect(downloadPeriodProblem("2026-12-05", "2026-12-01")).toBe("The last day is before the first.");
    expect(downloadPeriodProblem("2025-12-01", "2026-12-05")).toBe("Download at most a year at a time.");
    expect(downloadPeriodProblem("2025-12-05", "2026-12-05")).toBe("");
    const query = new URLSearchParams(exportQuery("2026-12-01", "2026-12-05"));
    expect(new Date(query.get("to")).getHours()).toBe(23);
  });
});
