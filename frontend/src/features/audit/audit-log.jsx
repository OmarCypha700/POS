"use client";

import { TableScreenSkeleton } from "@/components/skeleton-screens";
import { SkeletonTable } from "@/components/skeleton";
import Link from "next/link";
import { useRouter, useSearchParams } from "next/navigation";
import { useEffect, useState } from "react";

import { DataTable } from "@/components/data-table";
import { FormError } from "@/components/form-field";
import { Button } from "@/components/ui/button";
import { Input } from "@/components/ui/input";
import { Label } from "@/components/ui/label";
import { useSync } from "@/features/sync/sync-provider";
import { errorMessage } from "@/lib/errors";
import { auditApi } from "@/services/api/audit";
import { api } from "@/services/api/client";

import {
  auditQuery,
  changeLine,
  downloadPeriodProblem,
  exportQuery,
  filtersFromSearch,
  followingText,
  groupByDay,
  isoDay,
  trailHref,
} from "./audit-logic";

const selectClass = "h-10 rounded-lg border bg-card pl-3 text-sm shadow-xs";
const time = (iso) => new Date(iso).toLocaleTimeString([], { hour: "2-digit", minute: "2-digit" });

/**
 * Audit log (step 5.3, doc 19 §5.5): everything recorded, newest first, each in a plain
 * sentence with what changed. Filters by date, kind, person and branch; links from a sale,
 * product or person open their trail here. Branch managers see their branches only (D-P4).
 */
export function AuditLog() {
  const { till, online } = useSync();
  // The address bar holds the filters, so a link opens a trail and Back returns to it.
  const router = useRouter();
  const search = useSearchParams().toString();
  const filters = filtersFromSearch(search);
  const setFilters = (next) => {
    const value = typeof next === "function" ? next(filters) : next;
    const query = new URLSearchParams(Object.entries(value).filter(([, v]) => v)).toString();
    router.replace(query ? `/audit/?${query}` : "/audit/", { scroll: false });
  };
  const [offered, setOffered] = useState(null);
  // The events for one query; while `page.query` is not the current one, it is loading.
  const [page, setPage] = useState({ query: null, events: [], next: null, error: "" });
  const [loadingMore, setLoadingMore] = useState(false);
  const query = auditQuery(filters);

  useEffect(() => {
    if (!online) return undefined;
    let cancelled = false;
    auditApi.filters().then(
      (found) => !cancelled && setOffered(found),
      () => {},
    );
    return () => {
      cancelled = true;
    };
  }, [online]);

  useEffect(() => {
    if (!online) return undefined;
    let cancelled = false;
    auditApi.list(query).then(
      (found) => !cancelled && setPage({ query, events: found.results, next: found.next, error: "" }),
      (err) => !cancelled && setPage({ query, events: [], next: null, error: errorMessage(err) }),
    );
    return () => {
      cancelled = true;
    };
  }, [online, query]);

  async function more() {
    setLoadingMore(true);
    try {
      const found = await auditApi.list(null, page.next);
      setPage((p) => ({ ...p, events: [...p.events, ...found.results], next: found.next }));
    } catch (err) {
      setPage((p) => ({ ...p, error: errorMessage(err) }));
    } finally {
      setLoadingMore(false);
    }
  }

  const loading = page.query !== query || loadingMore;
  const error = page.query === query ? page.error : "";
  if (!till.context) return <TableScreenSkeleton filters selects={1} columns={5} />;
  if (!online) {
    return (
      <section className="grid gap-2">
        <h1 className="text-2xl font-semibold sm:text-[1.75rem]">Audit log</h1>
        <p className="text-sm text-muted-foreground">Connect to the server to read the audit log.</p>
      </section>
    );
  }

  const people = Object.fromEntries((offered?.people ?? []).map((p) => [p.id, p.name]));
  const following = followingText(filters, { people });
  const set = (key) => (value) => setFilters((f) => ({ ...f, [key]: value }));
  const days = groupByDay(page.query === query ? page.events : []);

  return (
    <section className="grid gap-4">
      <div>
        <h1 className="text-2xl font-semibold sm:text-[1.75rem]">Audit log</h1>
        <p className="text-sm text-muted-foreground">
          Everything done in the business, newest first. Entries are never changed or removed.
        </p>
      </div>

      {following && (
        <p className="flex flex-wrap items-center gap-2 rounded-md border bg-muted/40 px-3 py-2 text-sm" role="status">
          <span>
            Showing: <span className="font-medium">{following}</span>
          </span>
          <Button size="sm" variant="outline" onClick={() => setFilters({})}>
            Show everything
          </Button>
        </p>
      )}

      <Filters filters={filters} offered={offered} set={set} onClear={() => setFilters({})} />
      {(till.context.permissions ?? []).includes("audit.event.export") && <AuditDownload />}

      <FormError>{error}</FormError>
      {!loading && page.events.length === 0 && !error && (
        <p className="rounded-xl border border-dashed border-input bg-card/60 px-4 py-10 text-center text-sm text-muted-foreground">Nothing matches these filters.</p>
      )}
      {days.map(({ day, events }) => (
        <div key={day} className="grid gap-1">
          <h2 className="text-sm font-semibold text-muted-foreground">{day}</h2>
          <EventTable day={day} events={events} />
        </div>
      ))}
      {loading && <SkeletonTable rows={5} columns={4} />}
      {page.next && !loading && (
        <Button variant="outline" className="w-fit" onClick={more}>
          Show older
        </Button>
      )}
    </section>
  );
}

function Filters({ filters, offered, set, onClear }) {
  const any = ["from", "to", "area", "actor", "branch"].some((k) => filters[k]);
  return (
    <div className="flex flex-wrap items-end gap-3 text-sm" role="group" aria-label="Filters">
      <div className="grid gap-1">
        <Label htmlFor="audit-from">From</Label>
        <Input id="audit-from" type="date" className="w-40" value={filters.from ?? ""} onChange={(e) => set("from")(e.target.value)} />
      </div>
      <div className="grid gap-1">
        <Label htmlFor="audit-to">To</Label>
        <Input id="audit-to" type="date" className="w-40" value={filters.to ?? ""} onChange={(e) => set("to")(e.target.value)} />
      </div>
      <div className="grid gap-1">
        <Label htmlFor="audit-area">Kind</Label>
        <select id="audit-area" className={selectClass} value={filters.area ?? ""} onChange={(e) => set("area")(e.target.value)}>
          <option value="">Everything</option>
          {offered?.areas.map((a) => (
            <option key={a.code} value={a.code}>
              {a.label}
            </option>
          ))}
        </select>
      </div>
      <div className="grid gap-1">
        <Label htmlFor="audit-person">Person</Label>
        <select id="audit-person" className={selectClass} value={filters.actor ?? ""} onChange={(e) => set("actor")(e.target.value)}>
          <option value="">Anyone</option>
          {offered?.people.map((p) => (
            <option key={p.id} value={p.id}>
              {p.name}
            </option>
          ))}
        </select>
      </div>
      {(offered?.branches.length ?? 0) > 1 && (
        <div className="grid gap-1">
          <Label htmlFor="audit-branch">Branch</Label>
          <select id="audit-branch" className={selectClass} value={filters.branch ?? ""} onChange={(e) => set("branch")(e.target.value)}>
            <option value="">All branches</option>
            {offered.branches.map((b) => (
              <option key={b.id} value={b.id}>
                {b.name}
              </option>
            ))}
          </select>
        </div>
      )}
      {any && (
        <Button size="sm" variant="ghost" onClick={onClear}>
          Clear filters
        </Button>
      )}
    </div>
  );
}

/** One day's entries, newest first as the server sends them. */
function EventTable({ day, events }) {
  const where = (event) => [event.branch_name, event.device_name && `on ${event.device_name}`].filter(Boolean).join(" ");
  return (
    <DataTable
      label={`Audit log, ${day}`}
      columns={[
        {
          id: "time",
          header: "Time",
          className: "w-px whitespace-nowrap",
          cell: (event) => <span className="font-mono text-xs text-muted-foreground">{time(event.occurred_at)}</span>,
        },
        {
          id: "what",
          header: "What happened",
          cell: (event) => (
            <>
              {event.sentence}
              {where(event) && <span className="block text-xs text-muted-foreground md:hidden">{where(event)}</span>}
            </>
          ),
        },
        {
          id: "where",
          header: "Where",
          hideBelow: "md",
          className: "w-48",
          cell: (event) => <span className="text-xs text-muted-foreground">{where(event)}</span>,
        },
      ]}
      rows={events}
      rowKey={(event) => event.id}
      detailsLabel={() => "Show what changed"}
      details={(event) =>
        event.changes.length > 0 || event.reason ? (
          <ul className="grid gap-0.5 text-sm text-muted-foreground" aria-label="What changed">
            {event.changes.map((change, i) => (
              <li key={`${change.field}-${i}`}>{changeLine(change)}</li>
            ))}
            {event.reason && <li>Reason given: {event.reason}</li>}
            <li className="text-xs">Entry {event.seq}</li>
          </ul>
        ) : null
      }
    />
  );
}

/** "History" link to a record's or a person's audit trail, for those who may read the log. */
export function AuditTrailLink({ children = "History", ...target }) {
  const { till } = useSync();
  if (!(till.context?.permissions ?? []).includes("audit.event.view")) return null;
  return (
    <Link href={trailHref(target)} className="text-sm underline underline-offset-4">
      {children}
    </Link>
  );
}

/**
 * Download a period of the audit log (step 5.4, D-P5): a zip with a CSV to read, every entry
 * with its fingerprint, and a small checker anyone can run with Python. Needs the permission
 * for the whole business; the download itself is noted in the log.
 */
function AuditDownload() {
  const today = new Date();
  const [from, setFrom] = useState(isoDay(new Date(today.getFullYear(), today.getMonth(), 1)));
  const [to, setTo] = useState(isoDay(today));
  const [busy, setBusy] = useState(false);
  const [error, setError] = useState("");
  const [done, setDone] = useState(null);

  async function download(event) {
    event.preventDefault();
    setError("");
    setDone(null);
    const problem = downloadPeriodProblem(from, to);
    if (problem) return setError(problem);
    setBusy(true);
    try {
      const response = await api.getRaw(`/api/v1/audit-events/export?${exportQuery(from, to)}`);
      const blob = await response.blob();
      const disposition = response.headers.get("Content-Disposition") ?? "";
      const name = /filename="?([^";]+)"?/.exec(disposition)?.[1] ?? "audit.zip";
      const url = URL.createObjectURL(blob);
      const link = document.createElement("a");
      link.href = url;
      link.download = name;
      document.body.append(link);
      link.click();
      link.remove();
      setTimeout(() => URL.revokeObjectURL(url), 60_000);
      setDone({ name, sha256: response.headers.get("X-Content-SHA256") });
    } catch (err) {
      setError(errorMessage(err));
    } finally {
      setBusy(false);
    }
  }

  return (
    <details className="rounded-xl border bg-card shadow-card px-3 py-2 text-sm">
      <summary className="cursor-pointer font-medium">Download the audit log</summary>
      <form onSubmit={download} className="mt-2 grid gap-3">
        <p className="text-muted-foreground">
          A zip for a period of up to a year: a spreadsheet (CSV) to read, and every entry with its fingerprint, so
          anyone can check that nothing was changed or removed. The checker comes in the zip: with Python installed,
          run <code className="rounded bg-muted px-1">python verify_audit.py</code> followed by the zip&apos;s name.
          Downloads are noted in the log.
        </p>
        <div className="flex flex-wrap items-end gap-3">
          <div className="grid gap-1">
            <Label htmlFor="export-from">First day</Label>
            <Input id="export-from" type="date" className="w-40" value={from} onChange={(e) => setFrom(e.target.value)} />
          </div>
          <div className="grid gap-1">
            <Label htmlFor="export-to">Last day</Label>
            <Input id="export-to" type="date" className="w-40" value={to} onChange={(e) => setTo(e.target.value)} />
          </div>
          <Button type="submit" disabled={busy}>
            {busy ? "Preparing…" : "Download"}
          </Button>
        </div>
        <FormError>{error}</FormError>
        {done && (
          <p role="status" className="grid gap-0.5 text-success">
            <span>Downloaded {done.name}.</span>
            {done.sha256 && (
              <span className="break-all text-xs text-muted-foreground">File fingerprint (SHA-256): {done.sha256}</span>
            )}
          </p>
        )}
      </form>
    </details>
  );
}
