import Big from "big.js";

import { summariseDay } from "@/domain/summary";
import { dayBounds, DEFAULT_TIME_ZONE } from "@/domain/time";

/**
 * This device's summary for one business day (step 3.5). Works offline: it reads only what
 * was recorded on this device. Records are placed by the time the device recorded them,
 * the same rule the server uses, so once everything has synced the server's summary for
 * this device is identical. Records the server rejected are left out (as on the server).
 */

const counted = (row) => row.sync_status !== "needs_attention";

/** Payments of a local sale. Sales saved before step 3.1 have only a cash amount. */
function tendersOf(sale) {
  if (sale.tenders?.length) return sale.tenders;
  return [{ method: "cash", amount: sale.tendered, change: sale.change }];
}

/**
 * @param {import("../repo").LocalRepository} repo
 * @param {{ date: string, timeZone?: string, currency: string }} options  date "YYYY-MM-DD"
 */
export async function deviceDaySummary(repo, { date, timeZone = DEFAULT_TIME_ZONE, currency }) {
  const { from, to } = dayBounds(date, timeZone);
  const inDay = (row) => row.created_at >= from && row.created_at < to && counted(row);
  const [sales, entries, expenses, variants] = await Promise.all([
    repo.query("sales"),
    repo.query("customer_entries"),
    repo.query("expenses"),
    repo.query("variants"),
  ]);
  // Cost prices reach the device only for staff allowed to see them.
  const cost = new Map(variants.map((v) => [v.id, v.cost_price ?? null]));

  const daySales = sales.filter(inDay);
  const payments = entries.filter((e) => e.kind === "payment" && inDay(e));
  const dayExpenses = expenses.filter(inDay);
  const unsent = [...daySales, ...payments, ...dayExpenses].filter(
    (r) => r.sync_status === "pending",
  ).length;

  const figures = summariseDay({
    currency,
    sales: daySales.map((sale) => ({
      total: sale.total,
      tenders: tendersOf(sale).map((t) => ({ method: t.method, amount: t.amount, change: t.change ?? "0" })),
      lines: sale.lines.map((line) => ({
        quantity: line.quantity,
        line_total: line.line_total,
        cost_price: cost.get(line.variant_id) ?? null,
      })),
    })),
    payments: payments.map((e) => ({ method: e.method, amount: new Big(e.amount).abs().toFixed() })),
    expenses: dayExpenses.map((e) => ({ method: e.method, amount: e.amount })),
  });
  return { date, timezone: timeZone, from, to, currency, unsent, ...figures };
}
