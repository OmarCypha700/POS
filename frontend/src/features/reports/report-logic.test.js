import { describe, expect, it } from "vitest";

import { allowedReports, formatCell, isNumeric, periodPresets, REPORTS, reportUrl, reportVisuals } from "./report-logic";

describe("reports", () => {
  it("offers only the reports the person may see", () => {
    expect(allowedReports(["reporting.stock.view"]).map((r) => r.key)).toEqual(["on-hand", "movements"]);
    expect(allowedReports(["reporting.sales.view", "reporting.stock.view"])).toHaveLength(REPORTS.length);
    expect(allowedReports([])).toEqual([]);
  });

  it("has quick periods ending today", () => {
    const presets = Object.fromEntries(periodPresets("2026-03-05").map((p) => [p.id, [p.from, p.to]]));
    expect(presets).toEqual({
      today: ["2026-03-05", "2026-03-05"],
      yesterday: ["2026-03-04", "2026-03-04"],
      "7days": ["2026-02-27", "2026-03-05"],
      month: ["2026-03-01", "2026-03-05"],
      "last-month": ["2026-02-01", "2026-02-28"],
    });
  });

  it("builds the address for the screen and for the CSV", () => {
    const byDay = REPORTS.find((r) => r.key === "by-day");
    expect(reportUrl(byDay, { from: "2026-03-01", to: "2026-03-05" })).toBe(
      "/api/v1/reports/sales/by-day?from=2026-03-01&to=2026-03-05",
    );
    expect(reportUrl(byDay, { from: "2026-03-01", to: "2026-03-05", branch: "b1", download: true })).toBe(
      "/api/v1/reports/sales/by-day?from=2026-03-01&to=2026-03-05&branch=b1&download=csv",
    );
    const onHand = REPORTS.find((r) => r.key === "on-hand");
    expect(reportUrl(onHand, { from: "2026-03-01", to: "2026-03-05" })).toBe("/api/v1/reports/stock/on-hand?");
  });

  it("shows cells as the server gave them", () => {
    expect(formatCell({ kind: "money" }, "12.50", "GHS")).toBe("GHS 12.50");
    expect(formatCell({ kind: "quantity" }, "1.5", "GHS")).toBe("1.5");
    expect(formatCell({ kind: "count" }, 0, "GHS")).toBe("0");
    expect(formatCell({ kind: "money" }, null, "GHS")).toBe("—");
    expect(formatCell({ kind: "text" }, "", "GHS")).toBe("");
    expect(isNumeric({ kind: "count" })).toBe(true);
    expect(isNumeric({ kind: "text" })).toBe(false);
  });
});

describe("reportVisuals", () => {
  const columns = [
    { key: "product", label: "Product", kind: "text" },
    { key: "size", label: "Size", kind: "text" },
    { key: "sold", label: "Sold", kind: "quantity" },
    { key: "discounts", label: "Discounts", kind: "money" },
    { key: "net", label: "Net sales", kind: "money" },
  ];
  const rows = Array.from({ length: 10 }, (_, i) => ({
    product: `P${i}`,
    size: i === 0 ? "Large" : "",
    sold: String(i),
    discounts: "0.00",
    net: `${i * 10}.00`,
  }));
  const report = REPORTS.find((r) => r.key === "by-product");

  it("ranks the top rows by the chosen figure and notes the rest", () => {
    const { chart } = reportVisuals(report, { columns, rows, totals: null, notes: [] }, "GHS");
    expect(chart.type).toBe("rank");
    expect(chart.points).toHaveLength(8);
    expect(chart.points[0].label).toBe("P9");
    expect(chart.points.at(-1).label).toBe("P2");
    expect(chart.note).toBe("Top 8 of 10");
  });

  it("joins label parts and skips empty ones", () => {
    const { chart } = reportVisuals(report, { columns, rows: rows.slice(0, 2).map((r) => ({ ...r, net: "5" })), notes: [] }, "GHS");
    expect(chart.points.map((p) => p.label)).toEqual(["P0, Large", "P1"]);
  });

  it("takes headline figures from the totals, in the report's order, leaving out missing ones", () => {
    const totals = { net: "450.00", sold: "45", discounts: "0.00" };
    const { headline } = reportVisuals(report, { columns, rows, totals, notes: [] }, "GHS");
    expect(headline.map((h) => h.key)).toEqual(["net", "sold", "discounts"]);
    expect(headline[1].display).toBe("45");
  });

  it("draws nothing for a single row, all-zero figures, or a report without a chart", () => {
    expect(reportVisuals(report, { columns, rows: rows.slice(0, 1), notes: [] }, "GHS").chart).toBeNull();
    const zero = rows.map((r) => ({ ...r, net: "0.00" }));
    expect(reportVisuals(report, { columns, rows: zero, notes: [] }, "GHS").chart).toBeNull();
    const movements = REPORTS.find((r) => r.key === "movements");
    expect(reportVisuals(movements, { columns, rows, notes: [] }, "GHS")).toEqual({ headline: [], chart: null });
  });

  it("keeps the server's order for a trend", () => {
    const day = REPORTS.find((r) => r.key === "by-day");
    const dayColumns = [{ key: "date", label: "Date", kind: "text" }, { key: "net", label: "Net sales", kind: "money" }];
    const dayRows = [{ date: "2026-12-01", net: "30" }, { date: "2026-12-02", net: "10" }];
    const { chart } = reportVisuals(day, { columns: dayColumns, rows: dayRows, notes: [] }, "GHS");
    expect(chart.type).toBe("trend");
    expect(chart.points.map((p) => p.label)).toEqual(["2026-12-01", "2026-12-02"]);
  });
});
