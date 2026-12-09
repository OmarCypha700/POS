import { formatMoney } from "@/domain/money";
import { addDays } from "@/domain/time";

/**
 * The core reports (step 4.9). The server builds every figure and total; the screen shows
 * its table as it is, and the CSV is the same table, so the two always match.
 */
export const REPORTS = [
  { kind: "sales", key: "by-product", label: "Sales by product", group: "Sales", chart: { type: "rank", label: ["product", "size"], value: "net" }, headline: ["net", "sold", "discounts", "refunds"] },
  { kind: "sales", key: "by-category", label: "Sales by category", group: "Sales", chart: { type: "rank", label: ["category"], value: "net" }, headline: ["net", "sales_count", "discounts", "refunds"] },
  { kind: "sales", key: "by-staff", label: "Sales by staff member", group: "Sales", chart: { type: "rank", label: ["staff"], value: "net" }, headline: ["net", "sales_count", "discounts", "refunds"] },
  { kind: "sales", key: "by-till", label: "Sales by till", group: "Sales", chart: { type: "rank", label: ["till", "branch"], value: "net" }, headline: ["net", "sales_count", "discounts", "refunds"] },
  { kind: "sales", key: "by-day", label: "Sales by day", group: "Sales", chart: { type: "trend", label: ["date"], value: "net" }, headline: ["net", "sales_count", "discounts", "refunds"] },
  { kind: "sales", key: "payment-methods", label: "Payment methods", group: "Money", chart: { type: "rank", label: ["method"], value: "money_in" }, headline: ["money_in", "takings", "debts", "refunds"] },
  { kind: "sales", key: "discounts", label: "Discounts", group: "Money" },
  { kind: "sales", key: "voids-and-returns", label: "Voids and returns", group: "Money" },
  { kind: "sales", key: "shifts", label: "Shifts", group: "Money" },
  { kind: "stock", key: "on-hand", label: "Stock on hand", group: "Stock", noDates: true, headline: ["value", "on_hand"] },
  { kind: "stock", key: "movements", label: "Stock movements", group: "Stock" },
];

/** The Payments page (step 6.5): the same tables, built by the server, with CSV. */
export const PAYMENT_REPORTS = [
  { kind: "payments", key: "provider-payments", label: "Payments through the provider", group: "Confirmed" },
  { kind: "payments", key: "by-day", label: "Confirmed payments by day", group: "Confirmed", chart: { type: "trend", label: ["day"], value: "confirmed" }, headline: ["confirmed", "count", "fees", "not_used"] },
  { kind: "payments", key: "not-used", label: "Paid, not used", group: "To sort out" },
  { kind: "payments", key: "waiting", label: "Still waiting", group: "To sort out", noDates: true },
  { kind: "payments", key: "recorded", label: "Recorded, not confirmed", group: "To sort out" },
  { kind: "payments", key: "refunds", label: "Refunds through the provider", group: "To sort out" },
  { kind: "payments", key: "settlements", label: "Settlements", group: "Paid out", headline: ["net", "gross", "fees", "payments"] },
  { kind: "payments", key: "settlement-differences", label: "Settlement differences", group: "Paid out" },
  { kind: "payments", key: "payment-cost", label: "What payments cost", group: "Costs" },
];

export const REPORT_PERMISSIONS = {
  sales: "reporting.sales.view",
  stock: "reporting.stock.view",
  payments: "payments.reconciliation.view",
};

/** The reports this person may open, from a list (the Reports page's by default). */
export function allowedReports(permissions = [], reports = REPORTS) {
  return reports.filter((r) => permissions.includes(REPORT_PERMISSIONS[r.kind]));
}

/** Quick periods, from the business's today (YYYY-MM-DD). */
export function periodPresets(today) {
  const monthStart = `${today.slice(0, 7)}-01`;
  const lastMonthEnd = addDays(monthStart, -1);
  return [
    { id: "today", label: "Today", from: today, to: today },
    { id: "yesterday", label: "Yesterday", from: addDays(today, -1), to: addDays(today, -1) },
    { id: "7days", label: "Last 7 days", from: addDays(today, -6), to: today },
    { id: "month", label: "This month", from: monthStart, to: today },
    { id: "last-month", label: "Last month", from: `${lastMonthEnd.slice(0, 7)}-01`, to: lastMonthEnd },
  ];
}

export function reportUrl(report, { from, to, branch = "", download = false }) {
  const params = new URLSearchParams();
  if (!report.noDates) {
    params.set("from", from);
    params.set("to", to);
  }
  if (branch) params.set("branch", branch);
  if (download) params.set("download", "csv");
  return `/api/v1/reports/${report.kind}/${report.key}?${params}`;
}

/** A cell as shown on screen. Money gets the currency; an empty figure shows a dash, empty
 * text (e.g. a product without sizes) stays blank. */
export function formatCell(column, value, currency) {
  if (value === null || value === undefined || value === "") return column.kind === "text" ? "" : "—";
  if (column.kind === "money") return formatMoney(value, currency);
  return String(value);
}

/** Numbers line up on the right. */
export function isNumeric(column) {
  return ["money", "quantity", "count"].includes(column.kind);
}

const RANK_LIMIT = 8;

/**
 * What to draw above a report's table: headline figures from the server's totals, and a chart
 * for reports where one helps (a ranking, or change over time). The table stays the full record.
 */
export function reportVisuals(report, data, currency) {
  if (!report || !data) return { headline: [], chart: null };
  const byKey = new Map(data.columns.map((c) => [c.key, c]));
  const show = (column, value) => formatCell(column, value, currency);

  const headline = (report.headline ?? [])
    .filter((key) => byKey.has(key) && data.totals && data.totals[key] !== undefined && data.totals[key] !== null)
    .map((key) => ({ key, label: byKey.get(key).label, display: show(byKey.get(key), data.totals[key]) }));

  let chart = null;
  const spec = report.chart;
  const valueColumn = spec && byKey.get(spec.value);
  if (valueColumn && data.rows.length > 1) {
    const labelOf = (row) =>
      spec.label
        .map((k) => row[k])
        .filter((v) => v !== null && v !== undefined && v !== "")
        .join(", ") || "—";
    const points = data.rows.map((row) => ({
      label: labelOf(row),
      value: Number(row[spec.value]) || 0,
      display: show(valueColumn, row[spec.value]),
    }));
    if (spec.type === "trend") {
      chart = { type: "trend", label: `${valueColumn.label} by day`, points };
    } else {
      const ranked = [...points].sort((a, b) => b.value - a.value);
      chart = {
        type: "rank",
        label: valueColumn.label,
        points: ranked.slice(0, RANK_LIMIT),
        note: ranked.length > RANK_LIMIT ? `Top ${RANK_LIMIT} of ${ranked.length}` : null,
      };
    }
    if (!points.some((p) => p.value > 0)) chart = null;
  }
  return { headline, chart };
}
