"use client";

import { useEffect, useMemo, useState } from "react";

import { BarList, ColumnTrend, StatGrid, StatTile } from "@/components/data-viz";
import { FormError } from "@/components/form-field";
import { Button } from "@/components/ui/button";
import { Input } from "@/components/ui/input";
import { Label } from "@/components/ui/label";
import { businessDate, DEFAULT_TIME_ZONE } from "@/domain/time";
import { useSync } from "@/features/sync/sync-provider";
import { errorMessage } from "@/lib/errors";
import { api } from "@/services/api/client";

import { Download } from "lucide-react";

import { allowedReports, formatCell, isNumeric, periodPresets, REPORTS, reportUrl, reportVisuals } from "./report-logic";

const selectClass = "h-10 rounded-lg border bg-card pl-3 text-sm shadow-xs";

/**
 * Core reports (step 4.9): sales, money and stock, for a period and a branch, on screen and
 * as CSV. Online only: the figures come from the server, which has every till's records.
 */
export function Reports() {
  return <ReportBrowser />;
}

/**
 * The report screen itself, shared with the Payments page (step 6.5): a list of server-built
 * tables, a period, a branch and CSV. `toolbar` adds buttons; `rowActions(row, refresh)` adds a
 * last column of buttons for rows that carry `_actions`.
 */
export function ReportBrowser({
  title = "Reports",
  list = REPORTS,
  noAccess = "You do not have access to reports.",
  offlineNote = "Today's figures for this till are on Today.",
  toolbar = null,
  rowActions = null,
}) {
  const { till, online } = useSync();
  const permissions = till.context?.permissions;
  const reports = useMemo(() => allowedReports(permissions ?? [], list), [permissions, list]);
  const timeZone = till.context?.timezone || DEFAULT_TIME_ZONE;
  const today = businessDate(new Date(), timeZone);
  const [key, setKey] = useState(null);
  const [from, setFrom] = useState(today);
  const [to, setTo] = useState(today);
  const [branch, setBranch] = useState("");
  const [branches, setBranches] = useState([]);
  // What the last answer was for; the table is loading while it differs from what is chosen.
  const [state, setState] = useState({ url: null });
  const [version, setVersion] = useState(0); // bumped after an action, to load the table again
  const refresh = () => setVersion((v) => v + 1);
  const [download, setDownload] = useState({ busy: false, error: "" });
  const report = reports.find((r) => r.key === key) ?? reports[0];

  useEffect(() => {
    let cancelled = false;
    api.get("/api/v1/branches?page_size=200").then(
      (page) => !cancelled && setBranches(page.results),
      () => {},
    );
    return () => {
      cancelled = true;
    };
  }, []);

  const path = report ? reportUrl(report, { from, to, branch }) : null;
  const url = path ? `${path}#${version}` : null;
  useEffect(() => {
    if (!url || !online) return undefined;
    let cancelled = false;
    api.get(url.split("#")[0]).then(
      (data) => !cancelled && setState({ url, data }),
      (error) => !cancelled && setState({ url, error: errorMessage(error) }),
    );
    return () => {
      cancelled = true;
    };
  }, [url, online]);
  const loading = state.url !== url;

  async function downloadCsv() {
    setDownload({ busy: true, error: "" });
    try {
      const response = await api.getRaw(reportUrl(report, { from, to, branch, download: true }));
      const blob = await response.blob();
      const disposition = response.headers.get("Content-Disposition") ?? "";
      const name = /filename="?([^";]+)"?/.exec(disposition)?.[1] ?? `${report.key}.csv`;
      const url = URL.createObjectURL(blob);
      const link = document.createElement("a");
      link.href = url;
      link.download = name;
      document.body.append(link);
      link.click();
      link.remove();
      setTimeout(() => URL.revokeObjectURL(url), 60_000);
      setDownload({ busy: false, error: "" });
    } catch (err) {
      setDownload({ busy: false, error: errorMessage(err) });
    }
  }

  if (!till.context) return <p className="text-sm text-muted-foreground">Loading…</p>;
  if (!reports.length) {
    return <p className="text-sm text-muted-foreground">{noAccess}</p>;
  }
  if (!online) {
    return (
      <p className="rounded-xl border border-dashed border-input bg-card/60 px-4 py-10 text-center text-sm text-muted-foreground">
        {title} need an internet connection. {offlineNote}
      </p>
    );
  }

  const groups = [...new Set(reports.map((r) => r.group))];
  const presets = periodPresets(today);
  const data = state.error ? null : state.data;
  const currency = data?.currency ?? till.context.currency;
  const visuals = reportVisuals(report, data, currency);
  return (
    <section className="grid gap-5">
      <div className="flex flex-wrap items-end justify-between gap-3">
        <div className="grid gap-1">
          <h1 className="text-2xl font-semibold sm:text-[1.75rem]">{title}</h1>
          <p className="text-sm text-muted-foreground">
            {report.label}
            {!report.noDates && (from === to ? `, ${from}` : `, ${from} to ${to}`)}
          </p>
        </div>
        <Button type="button" variant="outline" onClick={downloadCsv} disabled={download.busy || !data}>
          <Download aria-hidden="true" />
          {download.busy ? "Preparing…" : "Download CSV"}
        </Button>
      </div>
      <div className="grid gap-3 rounded-2xl border bg-card p-4 shadow-card">
      <div className="flex flex-wrap items-end gap-3">
        <div className="grid gap-1.5">
          <Label htmlFor="report-key">Report</Label>
          <select id="report-key" value={report.key} onChange={(e) => setKey(e.target.value)} className={selectClass}>
            {groups.map((group) => (
              <optgroup key={group} label={group}>
                {reports
                  .filter((r) => r.group === group)
                  .map((r) => (
                    <option key={r.key} value={r.key}>
                      {r.label}
                    </option>
                  ))}
              </optgroup>
            ))}
          </select>
        </div>
        {!report.noDates && (
          <>
            <div className="grid gap-1.5">
              <Label htmlFor="report-from">From</Label>
              <Input id="report-from" type="date" value={from} max={to}
                onChange={(e) => e.target.value && setFrom(e.target.value)} />
            </div>
            <div className="grid gap-1.5">
              <Label htmlFor="report-to">To</Label>
              <Input id="report-to" type="date" value={to} min={from} max={today}
                onChange={(e) => e.target.value && setTo(e.target.value)} />
            </div>
          </>
        )}
        {branches.length > 1 && (
          <div className="grid gap-1.5">
            <Label htmlFor="report-branch">Branch</Label>
            <select id="report-branch" value={branch} onChange={(e) => setBranch(e.target.value)} className={selectClass}>
              <option value="">All my branches</option>
              {branches.map((b) => (
                <option key={b.id} value={b.id}>
                  {b.name}
                </option>
              ))}
            </select>
          </div>
        )}
        {toolbar?.({ from, to, refresh })}
      </div>
      {!report.noDates && (
        <div className="flex flex-wrap gap-1.5" role="group" aria-label="Quick periods">
          {presets.map((p) => {
            const active = p.from === from && p.to === to;
            return (
              <Button key={p.id} type="button" size="sm" className="rounded-full px-3.5" variant={active ? "default" : "outline"} aria-pressed={active}
                onClick={() => {
                  setFrom(p.from);
                  setTo(p.to);
                }}>
                {p.label}
              </Button>
            );
          })}
        </div>
      )}
      </div>
      <FormError>{download.error}</FormError>
      {loading && !data && !state.error && <p className="text-sm text-muted-foreground">Loading…</p>}
      {state.error && <FormError>{state.error}</FormError>}
      {data && visuals.headline.length > 0 && (
        <StatGrid className={loading ? "opacity-60" : ""}>
          {visuals.headline.map((h, i) => (
            <StatTile key={h.key} label={h.label} value={h.display} tone={i === 0 ? "highlight" : "default"} />
          ))}
        </StatGrid>
      )}
      {data && visuals.chart && (
        <div className={`rounded-2xl border bg-card p-5 shadow-card ${loading ? "opacity-60" : ""}`}>
          {visuals.chart.type === "trend" ? (
            <ColumnTrend points={visuals.chart.points} label={visuals.chart.label} />
          ) : (
            <BarList items={visuals.chart.points} label={visuals.chart.label} note={visuals.chart.note} />
          )}
        </div>
      )}
      {data && (
        <ReportTable
          data={data}
          currency={currency}
          loading={loading}
          rowActions={rowActions ? (row) => rowActions(row, refresh) : null}
        />
      )}
    </section>
  );
}

function ReportTable({ data, currency, loading, rowActions }) {
  const { columns, rows, totals, notes } = data;
  const actionColumn = Boolean(rowActions) && rows.some((r) => r._actions?.length);
  return (
    <div className={`grid gap-2 ${loading ? "opacity-60" : ""}`} aria-busy={loading}>
      <p className="text-sm text-muted-foreground">
        {data.title}
        {data.from && data.from !== data.to ? `, ${data.from} to ${data.to}` : `, ${data.from}`}, {rows.length}{" "}
        {rows.length === 1 ? "row" : "rows"}
      </p>
      <div className="overflow-x-auto rounded-xl border bg-card shadow-card">
        <table className="w-full text-sm">
          <thead className="bg-muted/60 text-left">
            <tr>
              {columns.map((c) => (
                <th key={c.key} scope="col" className={`whitespace-nowrap px-3 py-2 font-medium ${isNumeric(c) ? "text-right" : ""}`}>
                  {c.label}
                </th>
              ))}
              {actionColumn && (
                <th scope="col" className="px-3 py-2">
                  <span className="sr-only">Actions</span>
                </th>
              )}
            </tr>
          </thead>
          <tbody className="divide-y">
            {rows.map((row, i) => (
              // Rows have no id of their own; the server's order is stable.
              <tr key={i}>
                {columns.map((c) => (
                  <td key={c.key} className={`px-3 py-1.5 ${isNumeric(c) ? "whitespace-nowrap text-right tabular-nums" : ""}`}>
                    {formatCell(c, row[c.key], currency)}
                  </td>
                ))}
                {actionColumn && <td className="px-3 py-1.5">{row._actions?.length ? rowActions(row) : null}</td>}
              </tr>
            ))}
            {rows.length === 0 && (
              <tr>
                <td colSpan={columns.length + (actionColumn ? 1 : 0)} className="px-3 py-6 text-center text-muted-foreground">
                  Nothing in this period.
                </td>
              </tr>
            )}
          </tbody>
          {totals && rows.length > 0 && (
            <tfoot className="bg-muted/40 font-semibold [&_td]:border-t [&_td]:border-border">
              <tr>
                {columns.map((c, i) => (
                  <td key={c.key} className={`px-3 py-2 ${isNumeric(c) ? "whitespace-nowrap text-right tabular-nums" : ""}`}>
                    {i === 0 ? "Total" : c.key in totals ? formatCell(c, totals[c.key], currency) : ""}
                  </td>
                ))}
                {actionColumn && <td />}
              </tr>
            </tfoot>
          )}
        </table>
      </div>
      {notes.map((note) => (
        <p key={note} className="text-xs text-muted-foreground">
          {note}
        </p>
      ))}
    </div>
  );
}
