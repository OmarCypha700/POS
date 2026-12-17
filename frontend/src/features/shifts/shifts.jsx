"use client";

import { DetailScreenSkeleton, TableScreenSkeleton } from "@/components/skeleton-screens";
import { SkeletonTable } from "@/components/skeleton";
import Big from "big.js";
import { useEffect, useState } from "react";

import { DataTable } from "@/components/data-table";
import { FormError } from "@/components/form-field";
import { Button } from "@/components/ui/button";
import { formatMoney } from "@/domain/money";
import { useSync } from "@/features/sync/sync-provider";
import { errorMessage } from "@/lib/errors";
import { recentShifts } from "@/offline/shifts/shifts";
import { api } from "@/services/api/client";

import { differenceText, FigureRows, KIND_LABELS } from "./shift-bar";

const when = (iso) => (iso ? new Date(iso).toLocaleString() : "—");
const pill = "inline-block whitespace-nowrap rounded-full bg-muted px-2 py-0.5 text-xs font-medium";

function Difference({ value, currency }) {
  if (value == null) return <span className="text-muted-foreground">not worked out yet</span>;
  const short = new Big(value).lt(0);
  return (
    <span className={short ? "font-medium text-destructive" : undefined}>
      {differenceText(value, currency)}
    </span>
  );
}

/** Shifts: this till's (offline) and, for managers, every till's from the server (step 4.1). */
export function Shifts() {
  const { till } = useSync();
  const permissions = till.context?.permissions ?? [];
  const seesAll = permissions.includes("cash_management.shift.view");
  const operates = permissions.includes("cash_management.shift.operate") && till.context?.register_id;
  const [chosen, setTab] = useState(null);
  const tab = chosen ?? (seesAll ? "server" : "device"); // permissions arrive after the first render

  return (
    <section className="grid gap-4">
      <h1 className="text-2xl font-semibold sm:text-[1.75rem]">Shifts</h1>
      {seesAll && operates && (
        <div role="tablist" aria-label="Which shifts" className="flex gap-2">
          {[
            ["server", "All tills"],
            ["device", "This till"],
          ].map(([key, label]) => (
            <Button key={key} role="tab" size="sm" aria-selected={tab === key}
              variant={tab === key ? "default" : "outline"} onClick={() => setTab(key)}>
              {label}
            </Button>
          ))}
        </div>
      )}
      {tab === "server" && seesAll ? <ServerShifts /> : <DeviceShifts />}
    </section>
  );
}

function DeviceShifts() {
  const { repo, till, shiftVersion, status } = useSync();
  const [rows, setRows] = useState(null);
  const currency = till.context?.currency;
  useEffect(() => {
    let cancelled = false;
    recentShifts(repo, till.context?.register_id).then((r) => !cancelled && setRows(r));
    return () => {
      cancelled = true;
    };
  }, [repo, till.context?.register_id, shiftVersion, status?.waiting]);

  if (!rows) return <TableScreenSkeleton tabs={2} />;
  if (!rows.length) return <p className="text-sm text-muted-foreground">No shifts on this till yet. Open one from Checkout.</p>;
  const expected = (s) => s.server_expected_cash ?? s.expected_cash;
  const difference = (s) => s.server_difference ?? s.difference;
  const sent = (s) => {
    const state = s.status === "open" ? s.sync_status : s.close_sync_status;
    return state === "synced" ? "Sent" : state === "needs_attention" ? "Needs attention" : "Not sent yet";
  };
  const closed = (s, value) => (s.status === "closed" ? formatMoney(value, currency) : "");
  return (
    <DataTable
      label="Shifts on this till"
      pageSize={25}
      columns={[
        {
          id: "opened",
          header: "Opened",
          className: "min-w-32",
          sortValue: (s) => s.opened_at,
          cell: (s) => (
            <>
              <span className="font-medium">{when(s.opened_at)}</span>
              <span className="block text-xs text-muted-foreground sm:hidden">
                {s.status === "open" ? "Open" : "Closed"}, {sent(s)}
              </span>
              <span className="block text-xs text-muted-foreground md:hidden">
                Float {formatMoney(s.opening_float, currency)}
                {s.status === "closed" && `, counted ${formatMoney(s.counted_cash, currency)}`}
              </span>
            </>
          ),
        },
        {
          id: "status",
          header: "Status",
          hideBelow: "sm",
          cell: (s) => <span className={pill}>{s.status === "open" ? "Open" : "Closed"}</span>,
        },
        { id: "float", header: "Float", numeric: true, hideBelow: "md", cell: (s) => formatMoney(s.opening_float, currency) },
        { id: "closed", header: "Closed", hideBelow: "lg", cell: (s) => (s.status === "closed" ? when(s.closed_at) : "") },
        { id: "expected", header: "Expected", numeric: true, hideBelow: "lg", cell: (s) => closed(s, expected(s)) },
        { id: "counted", header: "Counted", numeric: true, hideBelow: "md", cell: (s) => closed(s, s.counted_cash) },
        {
          id: "difference",
          header: "Difference",
          numeric: true,
          cell: (s) => (s.status === "closed" ? <Difference value={difference(s)} currency={currency} /> : ""),
        },
        {
          id: "sent",
          header: "Server",
          hideBelow: "sm",
          cell: (s) => <span className="text-xs text-muted-foreground">{sent(s)}</span>,
        },
      ]}
      rows={rows}
      rowKey={(s) => s.id}
    />
  );
}

function ServerShifts() {
  const { online } = useSync();
  const [state, setState] = useState({ loading: true });
  const [statusFilter, setStatusFilter] = useState("");
  const tillName = (s) => s.register_name || s.register_code;

  useEffect(() => {
    if (!online) return undefined;
    let cancelled = false;
    const query = statusFilter ? `&status=${statusFilter}` : "";
    api.get(`/api/v1/shifts?page_size=50${query}`).then(
      (page) => !cancelled && setState({ loading: false, items: page.results }),
      (error) => !cancelled && setState({ loading: false, error: errorMessage(error) }),
    );
    return () => {
      cancelled = true;
    };
  }, [online, statusFilter]);

  if (!online) return <p className="text-sm text-muted-foreground">Connect to the internet to see every till&apos;s shifts.</p>;
  return (
    <div className="grid gap-3">
      <div className="flex gap-2" role="group" aria-label="Filter">
        {[["", "All"], ["open", "Open"], ["closed", "Closed"]].map(([key, label]) => (
          <Button key={key || "all"} size="sm" variant={statusFilter === key ? "default" : "outline"}
            aria-pressed={statusFilter === key} onClick={() => setStatusFilter(key)}>
            {label}
          </Button>
        ))}
      </div>
      {state.loading && <SkeletonTable rows={5} columns={4} />}
      <FormError>{state.error}</FormError>
      {state.items && (
        <DataTable
          label="Shifts"
          pageSize={25}
          pageKey={statusFilter}
          empty="No shifts yet."
          columns={[
            {
              id: "till",
              header: "Till",
              className: "min-w-32",
              sortValue: tillName,
              cell: (s) => (
                <>
                  <span className="font-medium">{tillName(s)}</span>
                  <span className="block text-muted-foreground">{s.branch_name}</span>
                  <span className="block text-xs text-muted-foreground md:hidden">{when(s.opened_at)}</span>
                </>
              ),
            },
            {
              id: "opened",
              header: "Opened",
              hideBelow: "md",
              sortValue: (s) => s.opened_at,
              cell: (s) => (
                <>
                  {when(s.opened_at)}
                  <span className="block text-xs text-muted-foreground">by {s.opened_by_name ?? "—"}</span>
                </>
              ),
            },
            {
              id: "closed",
              header: "Closed",
              hideBelow: "lg",
              sortValue: (s) => s.closed_at,
              cell: (s) =>
                s.closed_at && (
                  <>
                    {when(s.closed_at)}
                    <span className="block text-xs text-muted-foreground">by {s.closed_by_name ?? "—"}</span>
                  </>
                ),
            },
            {
              id: "difference",
              header: "Difference",
              numeric: true,
              cell: (s) =>
                s.status === "open" ? (
                  <span className={pill}>Open</span>
                ) : (
                  <Difference value={s.difference} currency={s.currency} />
                ),
            },
          ]}
          rows={state.items}
          rowKey={(s) => s.id}
          detailsLabel={(s) => `Breakdown of ${tillName(s)}, opened ${when(s.opened_at)}`}
          details={(s) => (
            <div className="max-w-lg text-sm">
              <ShiftDetail id={s.id} />
            </div>
          )}
        />
      )}
    </div>
  );
}

function ShiftDetail({ id }) {
  const [state, setState] = useState({ loading: true });
  useEffect(() => {
    let cancelled = false;
    api.get(`/api/v1/shifts/${id}`).then(
      (shift) => !cancelled && setState({ loading: false, shift }),
      (error) => !cancelled && setState({ loading: false, error: errorMessage(error) }),
    );
    return () => {
      cancelled = true;
    };
  }, [id]);
  if (state.loading) return <DetailScreenSkeleton />;
  if (state.error) return <FormError>{state.error}</FormError>;
  const { shift } = state;
  const currency = shift.currency;
  return (
    <div className="grid gap-3">
      <FigureRows figures={shift.figures} currency={currency} />
      {shift.status === "closed" && (
        <p>
          Counted {formatMoney(shift.counted_cash, currency)}: <Difference value={shift.difference} currency={currency} />
          {shift.client_expected_cash != null && shift.client_expected_cash !== shift.expected_cash && (
            <span className="text-muted-foreground"> (the till showed {formatMoney(shift.client_expected_cash, currency)})</span>
          )}
          {shift.close_note && <span className="block text-muted-foreground">Note: {shift.close_note}</span>}
        </p>
      )}
      {shift.movements.length > 0 && (
        <ul className="grid gap-1" aria-label="Cash in and out">
          {shift.movements.map((m) => (
            <li key={m.id} className="flex flex-wrap justify-between gap-2">
              <span>
                {KIND_LABELS[m.kind]}, {when(m.occurred_at)}
                {m.reason && `, ${m.reason}`}
                {m.recorded_by && `, ${m.recorded_by}`}
              </span>
              <span className="tabular-nums">{formatMoney(m.amount, currency)}</span>
            </li>
          ))}
        </ul>
      )}
      {shift.drawer_openings?.length > 0 && (
        <div className="grid gap-1">
          <h3 className="font-medium">Cash drawer opened</h3>
          <ul className="grid gap-1" aria-label="Cash drawer opened">
            {shift.drawer_openings.map((o) => (
              <li key={o.id} className="flex flex-wrap gap-x-2">
                <span>
                  {when(o.occurred_at)}, {o.reason === "no_sale" ? <strong>no sale</strong> : "cash sale"}
                  {o.opened_by && `, ${o.opened_by}`}
                </span>
                {o.note && <span className="text-muted-foreground">{o.note}</span>}
              </li>
            ))}
          </ul>
        </div>
      )}
    </div>
  );
}
