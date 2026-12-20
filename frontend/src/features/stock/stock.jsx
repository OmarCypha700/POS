"use client";

import { Dialog } from "@/components/dialog";
import { SkeletonTable } from "@/components/skeleton";
import { DetailScreenSkeleton } from "@/components/skeleton-screens";
import { Eye, PackageCheck, Undo2 } from "lucide-react";
import { useCallback, useEffect, useRef, useState } from "react";

import { Breadcrumbs } from "@/components/breadcrumbs";
import { DataTable } from "@/components/data-table";
import { FormError, FormField } from "@/components/form-field";
import { Button } from "@/components/ui/button";
import { Label } from "@/components/ui/label";
import { formatMoney } from "@/domain/money";
import { formatQuantity } from "@/features/checkout/cart";
import { pickableVariants } from "@/features/products/variant-logic";
import { useSync } from "@/features/sync/sync-provider";
import { errorMessage } from "@/lib/errors";
import { api } from "@/services/api/client";

import { expiryText } from "./batch-logic";
import { BatchSelect } from "./batch-select";
import { Batches } from "./batches";
import { useBatchesOn } from "./batches-on";
import {
  differenceText,
  filterSheet,
  receivePlan,
  STOCKTAKE_STATUS,
  TRANSFER_STATUS,
  transferLines,
} from "./stock-logic";

const when = (iso) => (iso ? new Date(iso).toLocaleString() : "—");
const selectClass = "h-10 rounded-lg border bg-card pl-3 text-sm shadow-xs";
const productLabel = (line) =>
  line.variant_name ? `${line.product_name} (${line.variant_name})` : line.product_name;
const batchText = (line) =>
  line.batch_number ? `Batch ${line.batch_number}, expires ${expiryText(line.expiry_date)}` : "";
const withBatch = (line) =>
  line.batch_number ? `${productLabel(line)}, batch ${line.batch_number}` : productLabel(line);

function useBranches() {
  const [branches, setBranches] = useState([]);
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
  return branches;
}

/** Runs an action, keeping its error and busy state; calls onDone after success. */
function useAction(onDone) {
  const [error, setError] = useState("");
  const [busy, setBusy] = useState(false);
  const run = async (action) => {
    setBusy(true);
    setError("");
    try {
      const result = await action();
      onDone?.(result);
      return result;
    } catch (err) {
      setError(errorMessage(err));
      return null;
    } finally {
      setBusy(false);
    }
  };
  return { run, error, busy, setError };
}

/**
 * Stock between branches and stocktakes (step 4.6). Back-office work: online only (D9).
 * Every rule is checked on the server; the screen only explains what will happen.
 */
export function Stock() {
  const { till, online } = useSync();
  const permissions = till.context?.permissions ?? [];
  const can = (code) => permissions.includes(code);
  const [chosen, setTab] = useState(null);
  const transfers = !till.context?.modules_off?.includes("transfers");
  const batches = useBatchesOn();
  const tab = chosen ?? (transfers ? "transfers" : "stocktakes");
  const branches = useBranches();

  if (!online) {
    return (
      <p className="rounded-xl border border-dashed border-input bg-card/60 px-4 py-10 text-center text-sm text-muted-foreground">
        Transfers and stocktakes need an internet connection. Selling keeps working offline.
      </p>
    );
  }
  return (
    <section className="grid gap-4">
      <h1 className="text-2xl font-semibold sm:text-[1.75rem]">Stock</h1>
      <div role="tablist" aria-label="Stock work" className="flex gap-2">
        {[
          ...(transfers ? [["transfers", "Transfers"]] : []),
          ["stocktakes", "Stocktakes"],
          ...(batches ? [["batches", "Batches"]] : []),
        ].map(([key, label]) => (
          <Button key={key} role="tab" size="sm" aria-selected={tab === key}
            variant={tab === key ? "default" : "outline"} onClick={() => setTab(key)}>
            {label}
          </Button>
        ))}
      </div>
      {tab === "transfers" ? (
        <Transfers branches={branches} can={can} homeBranch={till.context?.branch_id} />
      ) : tab === "batches" ? (
        <Batches branches={branches} can={can} currency={till.context?.currency} />
      ) : (
        <Stocktakes branches={branches} can={can} homeBranch={till.context?.branch_id}
          currency={till.context?.currency} />
      )}
    </section>
  );
}

// ------------------------------------------------------------------ transfers

function Transfers({ branches, can, homeBranch }) {
  const [state, setState] = useState({ loading: true });
  const [version, setVersion] = useState(0);
  const reload = useCallback(() => setVersion((v) => v + 1), []);
  useEffect(() => {
    let cancelled = false;
    api.get("/api/v1/stock-transfers?page_size=50").then(
      (page) => !cancelled && setState({ rows: page.results }),
      (error) => !cancelled && setState({ error: errorMessage(error) }),
    );
    return () => {
      cancelled = true;
    };
  }, [version]);

  const inTransit = state.rows?.filter((t) => t.status === "sent") ?? [];
  const done = state.rows?.filter((t) => t.status !== "sent") ?? [];
  return (
    <div className="grid gap-4">
      {can("inventory.transfer.send") && branches.length > 1 && (
        <NewTransfer branches={branches} homeBranch={homeBranch} onSent={reload} />
      )}
      {can("inventory.transfer.send") && branches.length < 2 && (
        <p className="text-sm text-muted-foreground">Add a second branch to send stock between branches.</p>
      )}
      {state.error && <FormError>{state.error}</FormError>}
      {state.rows && (
        <>
          <h2 className="text-lg font-semibold">In transit</h2>
          <TransferList rows={inTransit} can={can} onChanged={reload} empty="Nothing in transit." />
          <h2 className="text-lg font-semibold">Received and cancelled</h2>
          <TransferList rows={done} can={can} onChanged={reload} empty="No finished transfers yet." />
        </>
      )}
      {state.loading && <SkeletonTable rows={5} columns={4} />}
    </div>
  );
}

/** Find a stock-tracked product by name, SKU or barcode and pick one of its sizes (also used
 * by Suppliers): `onPick({ variant_id, name, sku })`. */
export function ProductSearch({ onPick, label = "Add a product", id = "transfer-product" }) {
  const [term, setTerm] = useState("");
  const [results, setResults] = useState([]);
  useEffect(() => {
    let cancelled = false;
    const text = term.trim();
    if (!text) return undefined;
    const timer = setTimeout(() => {
      api.get(`/api/v1/products?page_size=10&search=${encodeURIComponent(text)}`).then(
        (page) => !cancelled && setResults(pickableVariants(page.results, { trackedOnly: true })),
        () => {},
      );
    }, 200);
    return () => {
      cancelled = true;
      clearTimeout(timer);
    };
  }, [term]);
  const shown = term.trim() ? results : [];
  return (
    <div className="grid gap-1.5">
      <Label htmlFor={id}>{label}</Label>
      <input id={id} value={term} onChange={(e) => setTerm(e.target.value)}
        placeholder="Name, SKU or barcode" className={selectClass} autoComplete="off" />
      {shown.length > 0 && (
        <ul className="divide-y overflow-hidden rounded-xl border bg-card shadow-card" aria-label="Matching products">
          {shown.map((p) => (
            <li key={p.id}>
              <button type="button" className="w-full px-3 py-2 text-left text-sm hover:bg-muted"
                onClick={() => {
                  onPick(p);
                  setTerm("");
                }}>
                {p.name} {p.sku && <span className="font-mono text-xs text-muted-foreground">{p.sku}</span>}
              </button>
            </li>
          ))}
        </ul>
      )}
    </div>
  );
}

function NewTransfer({ branches, homeBranch, onSent }) {
  const [open, setOpen] = useState(false);
  const [from, setFrom] = useState(null);
  const [to, setTo] = useState("");
  const [rows, setRows] = useState([]);
  const [note, setNote] = useState("");
  const fromId = from ?? homeBranch ?? branches[0]?.id ?? "";
  const batchesOn = useBatchesOn();
  const nextRow = useRef(0);
  const setRow = (key, change) =>
    setRows((r) => r.map((x) => (x.key === key ? { ...x, ...change } : x)));
  const { run, error, busy, setError } = useAction((transfer) => {
    setRows([]);
    setNote("");
    setOpen(false);
    onSent(transfer);
  });
  // A batched product can be added again, to send from a second batch.
  const addRow = (product) => {
    const tracked = batchesOn && Boolean(product.track_batches);
    setRows((r) =>
      !tracked && r.some((x) => x.variant === product.variant_id)
        ? r
        : [...r, { key: (nextRow.current += 1), variant: product.variant_id, name: product.name, quantity: "", tracked, batch: "" }],
    );
  };
  const submit = (event) => {
    event.preventDefault();
    const lines = transferLines(rows);
    if (!to) return setError("Choose the branch to send to.");
    if (!lines.length) return setError("Add at least one product with a quantity.");
    if (rows.some((r) => r.tracked && !r.batch)) return setError("Choose a batch for each batched product.");
    return run(() =>
      api.post("/api/v1/stock-transfers", { from_branch: fromId, to_branch: to, lines, note }),
    );
  };
  return (
    <>
      <Button size="sm" className="justify-self-start" onClick={() => setOpen(true)}>
        Send stock to another branch
      </Button>
      <Dialog open={open} onClose={() => setOpen(false)} title="Send stock to another branch" className="w-[min(34rem,calc(100vw-1.5rem))]">
    <form onSubmit={submit} className="grid gap-3" aria-label="New transfer">
      <div className="flex flex-wrap gap-3">
        <div className="grid gap-1.5">
          <Label htmlFor="transfer-from">From</Label>
          <select id="transfer-from" className={selectClass} value={fromId} onChange={(e) => setFrom(e.target.value)}>
            {branches.map((b) => (
              <option key={b.id} value={b.id}>{b.name}</option>
            ))}
          </select>
        </div>
        <div className="grid gap-1.5">
          <Label htmlFor="transfer-to">To</Label>
          <select id="transfer-to" className={selectClass} value={to} onChange={(e) => setTo(e.target.value)}>
            <option value="">Choose a branch</option>
            {branches.filter((b) => b.id !== fromId).map((b) => (
              <option key={b.id} value={b.id}>{b.name}</option>
            ))}
          </select>
        </div>
      </div>
      <ProductSearch onPick={addRow} />
      {rows.length > 0 && (
        <ul className="grid gap-2" aria-label="Products to send">
          {rows.map((row, i) => (
            <li key={row.key} className="flex flex-wrap items-end gap-2 text-sm">
              <span className="min-w-40 flex-1">{row.name}</span>
              {row.tracked && (
                <BatchSelect key={fromId} id={`send-batch-${row.key}`} variant={row.variant} branch={fromId}
                  value={row.batch} earliestFirst onChange={(batch) => setRow(row.key, { batch })} />
              )}
              <FormField id={`send-qty-${i}`} label="Quantity" inputMode="decimal" value={row.quantity}
                onChange={(e) => setRow(row.key, { quantity: e.target.value })} />
              <Button type="button" size="sm" variant="outline"
                onClick={() => setRows((r) => r.filter((_, j) => j !== i))}>
                Remove
              </Button>
            </li>
          ))}
        </ul>
      )}
      <FormField id="transfer-note" label="Note (optional)" value={note} onChange={(e) => setNote(e.target.value)} />
      <FormError>{error}</FormError>
      <div className="flex gap-2">
        <Button type="submit" size="sm" disabled={busy}>{busy ? "Sending…" : "Send"}</Button>
        <Button type="button" size="sm" variant="outline" onClick={() => setOpen(false)}>Close</Button>
      </div>
      <p className="text-xs text-muted-foreground">
        The stock leaves this branch now and shows as in transit until the other branch receives it.
      </p>
    </form>
      </Dialog>
    </>
  );
}

const pill = "inline-block whitespace-nowrap rounded-full bg-muted px-2 py-0.5 text-xs font-medium";

function TransferList({ rows, can, onChanged, empty }) {
  const [at, setAt] = useState(null); // { id, mode: "receive" | "cancel" }
  const toggle = (id, mode) => setAt((c) => (c?.id === id && c.mode === mode ? null : { id, mode }));
  const anyOpen = rows.some((t) => t.status === "sent");
  const missing = (l) => Number(l.shortfall ?? 0) > 0;
  const items = (t) => t.lines.map((l) => `${withBatch(l)} × ${formatQuantity(l.quantity_sent)}`).join(", ");
  const route = (t) => `${t.from_branch_name} → ${t.to_branch_name}`;
  const status = (t) => (
    <>
      <span className={pill}>{TRANSFER_STATUS[t.status] ?? t.status}</span>
      {t.lines.some(missing) && <span className="ml-1 text-xs font-medium text-destructive">Items missing</span>}
    </>
  );
  const selected = at ? (rows.filter((t) => t.id === at.id && t.status === "sent").map((transfer) => ({ transfer, mode: at.mode }))[0] ?? null) : null;
  const done = () => {
    setAt(null);
    onChanged();
  };
  return (
    <>
    <DataTable
      label="Transfers"
      pageSize={10}
      empty={empty}
      columns={[
        {
          id: "number",
          header: "Transfer",
          className: "min-w-32",
          sortValue: (t) => t.number,
          cell: (t) => (
            <>
              <span className="font-medium whitespace-nowrap">{t.number}</span>
              <span className="block text-muted-foreground md:hidden">{route(t)}</span>
              <span className="mt-1 block sm:hidden">{status(t)}</span>
            </>
          ),
        },
        {
          id: "route",
          header: "From and to",
          hideBelow: "md",
          sortValue: route,
          cell: (t) => (
            <>
              {route(t)}
              <span className="line-clamp-2 text-xs text-muted-foreground">{items(t)}</span>
            </>
          ),
        },
        { id: "status", header: "Status", hideBelow: "sm", sortValue: (t) => t.status, cell: status },
        { id: "sent", header: "Sent", hideBelow: "lg", sortValue: (t) => t.sent_at, cell: (t) => when(t.sent_at) },
      ]}
      rows={rows}
      rowKey={(t) => t.id}
      detailsLabel={(t) => `Items on ${t.number}`}
      details={(t) => (
        <div className="grid gap-1 text-sm">
          <ul className="grid gap-0.5">
            {t.lines.map((l) => (
              <li key={l.id}>
                {withBatch(l)}: {formatQuantity(l.quantity_sent)} sent
                {l.quantity_received != null && `, ${formatQuantity(l.quantity_received)} received`}
                {missing(l) && (
                  <span className="font-medium text-destructive"> ({formatQuantity(l.shortfall)} missing)</span>
                )}
              </li>
            ))}
          </ul>
          {t.note && <p>Note: {t.note}</p>}
          <p className="text-xs text-muted-foreground">
            Sent {when(t.sent_at)} by {t.sent_by_name}
            {t.status === "received" &&
              `. Received ${when(t.received_at)} by ${t.received_by_name}${t.receive_note ? ` — ${t.receive_note}` : ""}`}
            {t.status === "cancelled" && `. Called back: ${t.receive_note}`}
          </p>
        </div>
      )}
      actions={
        anyOpen
          ? (t) =>
              t.status !== "sent"
                ? []
                : [
                    can("inventory.transfer.receive") && {
                      label: "Receive", name: `Receive ${t.number}`, icon: PackageCheck, primary: true,
                      active: at?.id === t.id && at.mode === "receive", onClick: () => toggle(t.id, "receive"),
                    },
                    can("inventory.transfer.send") && {
                      label: "Call back", name: `Call back ${t.number}`, icon: Undo2,
                      active: at?.id === t.id && at.mode === "cancel", onClick: () => toggle(t.id, "cancel"),
                    },
                  ].filter(Boolean)
          : undefined
      }
    />
      {selected && (
        selected.mode === "receive" ? (
          <ReceiveForm transfer={selected.transfer} onDone={done} onClose={() => setAt(null)} />
        ) : (
          <CancelTransfer transfer={selected.transfer} onDone={done} onClose={() => setAt(null)} />
        )
      )}
    </>
  );
}

function ReceiveForm({ transfer, onDone, onClose }) {
  const [entered, setEntered] = useState({});
  const [note, setNote] = useState("");
  const { run, error, busy, setError } = useAction(onDone);
  const plan = receivePlan(transfer.lines, entered);
  const submit = (event) => {
    event.preventDefault();
    if (plan.invalid.length) return setError("Type a number for each quantity, or leave it blank.");
    if (plan.over.length) return setError("More than was sent. Receive what was sent and record the extra separately.");
    if (plan.short.length && !note.trim()) return setError("Some items are missing. Add a note saying what happened.");
    return run(() =>
      api.post(`/api/v1/stock-transfers/${transfer.id}/receive`, { lines: plan.lines, note }),
    );
  };
  return (
    <Dialog open onClose={onClose} title={`Receive ${transfer.number}`} description="Count what arrived. Leave a line blank if it all arrived."
      className="w-[min(34rem,calc(100vw-1.5rem))]">
    <form onSubmit={submit} className="grid gap-3" aria-label={`Receive ${transfer.number}`}>
      {transfer.lines.map((l) => (
        <FormField key={l.id} id={`recv-${l.id}`} label={`${withBatch(l)} (sent ${formatQuantity(l.quantity_sent)})`}
          inputMode="decimal" placeholder={formatQuantity(l.quantity_sent)} value={entered[l.id] ?? ""}
          onChange={(e) => setEntered((x) => ({ ...x, [l.id]: e.target.value }))} />
      ))}
      <FormField id={`recv-note-${transfer.id}`} label={plan.short.length ? "What happened to the missing items?" : "Note (optional)"}
        value={note} onChange={(e) => setNote(e.target.value)} required={plan.short.length > 0} />
      <FormError>{error}</FormError>
      <div className="flex gap-2">
        <Button type="submit" disabled={busy}>{busy ? "Saving…" : "Receive into stock"}</Button>
        <Button type="button" variant="ghost" onClick={onClose}>Cancel</Button>
      </div>
    </form>
    </Dialog>
  );
}

function CancelTransfer({ transfer, onDone, onClose }) {
  const [reason, setReason] = useState("");
  const { run, error, busy } = useAction(onDone);
  return (
    <Dialog open onClose={onClose} title={`Call back ${transfer.number}`}>
    <form className="grid gap-3"
      onSubmit={(e) => {
        e.preventDefault();
        run(() => api.post(`/api/v1/stock-transfers/${transfer.id}/cancel`, { reason }));
      }}>
      <FormField id={`cancel-${transfer.id}`} label="Why is it called back?" value={reason}
        onChange={(e) => setReason(e.target.value)} required hint="The stock goes back into the sending branch." />
      <FormError>{error}</FormError>
      <div className="flex gap-2">
        <Button type="submit" variant="outline" disabled={busy}>{busy ? "Saving…" : "Call back the transfer"}</Button>
        <Button type="button" variant="ghost" onClick={onClose}>Keep it</Button>
      </div>
    </form>
    </Dialog>
  );
}

// ------------------------------------------------------------------ stocktakes

function Stocktakes({ branches, can, homeBranch, currency }) {
  const [rows, setRows] = useState(null);
  const [error, setError] = useState("");
  const [openId, setOpenId] = useState(null);
  const [showCancelled, setShowCancelled] = useState(false);
  const [version, setVersion] = useState(0);
  const reload = useCallback(() => setVersion((v) => v + 1), []);
  useEffect(() => {
    let cancelled = false;
    api.get("/api/v1/stocktakes?page_size=50").then(
      (page) => !cancelled && setRows(page.results),
      (err) => !cancelled && setError(errorMessage(err)),
    );
    return () => {
      cancelled = true;
    };
  }, [version]);

  if (openId) {
    return (
      <StocktakeSheet id={openId} can={can} currency={currency}
        onClose={() => {
          setOpenId(null);
          reload();
        }} />
    );
  }
  // Thrown-away counts are kept for the record, but out of the way unless asked for.
  const cancelledCount = rows?.filter((t) => t.status === "cancelled").length ?? 0;
  const shown = rows && (showCancelled ? rows : rows.filter((t) => t.status !== "cancelled"));
  return (
    <div className="grid gap-4">
      {can("inventory.stock.adjust") && (
        <StartStocktake branches={branches} homeBranch={homeBranch} onStarted={(t) => setOpenId(t.id)} />
      )}
      <FormError>{error}</FormError>
      {rows === null && !error && <SkeletonTable rows={5} columns={4} />}
      {cancelledCount > 0 && (
        <label className="flex min-h-11 cursor-pointer items-center gap-2 justify-self-end text-sm">
          <input type="checkbox" role="switch" className="peer sr-only" checked={showCancelled}
            onChange={(e) => setShowCancelled(e.target.checked)} />
          <span aria-hidden="true"
            className="relative h-5 w-9 shrink-0 rounded-full bg-input transition-colors peer-checked:bg-primary peer-focus-visible:ring-3 peer-focus-visible:ring-ring/50 after:absolute after:top-0.5 after:left-0.5 after:size-4 after:rounded-full after:bg-background after:shadow-sm after:transition-transform peer-checked:after:translate-x-4" />
          Show cancelled ({cancelledCount})
        </label>
      )}
      {rows && (
        <DataTable
          label="Stocktakes"
          pageSize={25}
          empty={cancelledCount > 0 ? "No stocktakes apart from cancelled ones." : "No stocktakes yet."}
          onRowClick={(t) => setOpenId(t.id)}
          columns={[
            {
              id: "number",
              header: "Stocktake",
              className: "min-w-32",
              sortValue: (t) => t.number,
              cell: (t) => (
                <>
                  <span className="font-medium whitespace-nowrap">{t.number}</span>
                  <span className="block text-muted-foreground md:hidden">{t.branch_name}</span>
                  <span className="mt-1 block sm:hidden">
                    <span className={pill}>{STOCKTAKE_STATUS[t.status] ?? t.status}</span>
                  </span>
                </>
              ),
            },
            { id: "branch", header: "Branch", hideBelow: "md", sortValue: (t) => t.branch_name, cell: (t) => t.branch_name },
            {
              id: "status",
              header: "Status",
              hideBelow: "sm",
              sortValue: (t) => t.status,
              cell: (t) => <span className={pill}>{STOCKTAKE_STATUS[t.status] ?? t.status}</span>,
            },
            {
              id: "progress",
              header: "Counted",
              cell: (t) => (
                <span className="text-muted-foreground">
                  {t.totals.lines_counted} of {t.totals.lines_total} counted, {t.totals.lines_different} differ
                </span>
              ),
            },
            {
              id: "started",
              header: "Started",
              hideBelow: "lg",
              sortValue: (t) => t.created_at,
              cell: (t) => `${when(t.created_at)} by ${t.started_by_name}`,
            },
          ]}
          rows={shown}
          rowKey={(t) => t.id}
          actions={(t) => [{ label: "Open", name: `Open ${t.number}`, icon: Eye, primary: true, onClick: () => setOpenId(t.id) }]}
        />
      )}
    </div>
  );
}

function StartStocktake({ branches, homeBranch, onStarted }) {
  const [branch, setBranch] = useState(null);
  const [note, setNote] = useState("");
  const branchId = branch ?? homeBranch ?? branches[0]?.id ?? "";
  const { run, error, busy } = useAction(onStarted);
  return (
    <form className="flex flex-wrap items-end gap-3 rounded-xl border bg-card shadow-card p-3" aria-label="Start a stocktake"
      onSubmit={(e) => {
        e.preventDefault();
        run(() => api.post("/api/v1/stocktakes", { branch: branchId, note }));
      }}>
      <div className="grid gap-1.5">
        <Label htmlFor="stocktake-branch">Branch</Label>
        <select id="stocktake-branch" className={selectClass} value={branchId} onChange={(e) => setBranch(e.target.value)}>
          {branches.map((b) => (
            <option key={b.id} value={b.id}>{b.name}</option>
          ))}
        </select>
      </div>
      <div className="flex-1">
        <FormField id="stocktake-note" label="Note (optional)" value={note} onChange={(e) => setNote(e.target.value)}
          placeholder="e.g. month-end count" />
      </div>
      <Button type="submit" size="sm" disabled={busy || !branchId}>{busy ? "Starting…" : "Start a stocktake"}</Button>
      <div className="basis-full"><FormError>{error}</FormError></div>
    </form>
  );
}

function StocktakeSheet({ id, can, currency, onClose }) {
  const [take, setTake] = useState(null);
  const [search, setSearch] = useState("");
  const [reason, setReason] = useState("");
  const [finding, setFinding] = useState(false);
  const batchesOn = useBatchesOn();
  const { run, error, busy } = useAction((result) => result && setTake(result));
  const load = useCallback(() => api.get(`/api/v1/stocktakes/${id}`).then(setTake), [id]);
  useEffect(() => {
    load().catch(() => {});
  }, [load]);

  if (!take) return <DetailScreenSkeleton rows={6} />;
  const counting = take.status === "counting";
  const waiting = take.status === "waiting_approval";
  const totals = take.totals;
  const act = (verb, body = {}) => run(() => api.post(`/api/v1/stocktakes/${id}/${verb}`, body));
  const saveCount = async (line, value) => {
    const text = value.trim();
    if (text === (line.counted == null ? "" : String(Number(line.counted)))) return;
    await run(async () => {
      await api.post(`/api/v1/stocktakes/${id}/count`, {
        variant: line.variant, batch: line.batch, counted: text === "" ? null : text,
      });
      return api.get(`/api/v1/stocktakes/${id}`);
    });
  };
  const lines = filterSheet(take.lines, search, { uncountedFirst: counting });
  // Products counted by batch: their other row is the stock in none.
  const batched = new Set(
    take.lines.filter((l) => l.batch || (batchesOn && l.track_batches)).map((l) => l.variant),
  );
  const rowName = (line) =>
    batched.has(line.variant) ? `${productLabel(line)}, ${line.batch_number ? `batch ${line.batch_number}` : "no batch"}` : productLabel(line);

  return (
    <div className="grid gap-4">
      <Breadcrumbs items={[{ label: "Stocktakes", onClick: onClose }, { label: take.number }]} />
      <div className="flex flex-wrap items-center gap-3">
        <h2 className="text-lg font-semibold">Stocktake {take.number}, {take.branch_name}</h2>
        <span className="rounded bg-muted px-1.5 text-xs">{STOCKTAKE_STATUS[take.status] ?? take.status}</span>
      </div>
      <p className="text-sm" aria-live="polite">
        {totals.lines_counted} of {totals.lines_total} counted, {totals.lines_different} differ
        {totals.percent_different != null && ` (${Number(totals.percent_different)}% of counted)`}
        {totals.difference_value != null && `, worth ${formatMoney(totals.difference_value, currency)} at cost`}
      </p>
      {counting && (
        <p className="text-xs text-muted-foreground">
          Type what is on the shelf. The system compares it with its record at the moment you count, so
          selling can go on. Products you do not count are left as they are. Large differences wait for a
          branch manager.
        </p>
      )}
      {waiting && (
        <div className="grid gap-2 rounded-xl border bg-card shadow-card p-3 text-sm">
          <p>
            Waiting for a branch manager: the differences are large.
            {take.approval_status && take.approval_status !== "pending" && ` The request is ${take.approval_status}.`}
          </p>
          {can("inventory.stocktake.approve") && take.approval_status === "pending" && (
            <>
              <FormField id="stocktake-reason" label="Note (optional)" value={reason} onChange={(e) => setReason(e.target.value)} />
              <div className="flex gap-2">
                <Button size="sm" disabled={busy} onClick={() => act("approve", { reason })}>Approve and apply</Button>
                <Button size="sm" variant="outline" disabled={busy} onClick={() => act("decline", { reason })}>
                  Send back for recount
                </Button>
              </div>
            </>
          )}
          <div className="flex flex-wrap gap-2">
            {take.approval_status === "approved" && can("inventory.stock.adjust") && (
              <Button size="sm" disabled={busy} onClick={() => act("apply")}>Apply the approved count</Button>
            )}
            {take.approval_status !== "approved" && can("inventory.stock.adjust") && (
              <Button size="sm" variant="outline" disabled={busy} onClick={() => act("reopen")}>Back to counting</Button>
            )}
          </div>
        </div>
      )}
      <FormError>{error}</FormError>
      <div className="grid gap-1.5">
        <Label htmlFor="sheet-filter">Find on the sheet</Label>
        <input id="sheet-filter" value={search} onChange={(e) => setSearch(e.target.value)}
          placeholder="Name or SKU" className={selectClass} />
      </div>
      <DataTable
        label={`Count sheet ${take.number}`}
        empty="Nothing on the sheet matches."
        columns={[
          {
            id: "product",
            header: "Product",
            className: "min-w-32 [overflow-wrap:anywhere]",
            cell: (line) => (
              <>
                {productLabel(line)}
                {line.sku && <span className="ml-1 font-mono text-xs text-muted-foreground">{line.sku}</span>}
                {batched.has(line.variant) && (
                  <span className="block text-xs">{batchText(line) || "No batch"}</span>
                )}
                <span className="block text-xs text-muted-foreground sm:hidden">
                  Recorded: {line.expected == null ? "—" : formatQuantity(line.expected)}
                </span>
              </>
            ),
          },
          {
            id: "counted",
            header: "Counted",
            cell: (line) =>
              counting && can("inventory.stock.adjust") ? (
                <input aria-label={`Counted ${rowName(line)}`} inputMode="decimal"
                  defaultValue={line.counted == null ? "" : String(Number(line.counted))}
                  key={`${line.id}-${line.counted}`}
                  onBlur={(e) => saveCount(line, e.target.value)}
                  onKeyDown={(e) => e.key === "Enter" && e.currentTarget.blur()}
                  className="h-10 w-20 rounded-lg border border-input bg-card px-2 text-base shadow-xs sm:h-8 sm:w-24 sm:text-sm" />
              ) : line.counted == null ? "—" : formatQuantity(line.counted),
          },
          {
            id: "recorded",
            header: "Recorded",
            numeric: true,
            hideBelow: "sm",
            cell: (line) => (
              <span className="text-muted-foreground">{line.expected == null ? "—" : formatQuantity(line.expected)}</span>
            ),
          },
          {
            id: "difference",
            header: "Difference",
            numeric: true,
            cell: (line) => {
              const diff = differenceText(line);
              return <span className={diff && diff !== "0" ? "font-medium text-destructive" : ""}>{diff || "—"}</span>;
            },
          },
        ]}
        rows={lines}
        rowKey={(line) => line.id}
      />
      {counting && can("inventory.stock.adjust") && batchesOn && batched.size > 0 && (
        <Button size="sm" variant="outline" className="justify-self-start" onClick={() => setFinding(true)}>
          Add a batch found on the shelf
        </Button>
      )}
      {finding && (
        <FoundBatch id={id} lines={take.lines.filter((l) => batched.has(l.variant))}
          onClose={() => setFinding(false)}
          onSaved={(updated) => {
            setTake(updated);
            setFinding(false);
          }} />
      )}
      {counting && can("inventory.stock.adjust") && (
        <div className="flex flex-wrap gap-2">
          <Button size="sm" disabled={busy || totals.lines_counted === 0} onClick={() => act("submit")}>
            Finish counting
          </Button>
          <Button size="sm" variant="outline" disabled={busy} onClick={() => act("cancel", { reason: "" })}>
            Throw this count away
          </Button>
        </div>
      )}
      {take.status === "applied" && (
        <p className="text-sm text-muted-foreground">Applied {when(take.applied_at)}. The differences are in the stock history.</p>
      )}
    </div>
  );
}

/** A batch on the shelf that the sheet has no row for. */
function FoundBatch({ id, lines, onClose, onSaved }) {
  const products = [...new Map(lines.map((l) => [l.variant, productLabel(l)]))];
  const [form, setForm] = useState({ variant: products[0]?.[0] ?? "", batch_number: "", expiry_date: "", counted: "" });
  const set = (name) => (e) => setForm({ ...form, [name]: e.target.value });
  const { run, error, busy } = useAction(onSaved);
  return (
    <Dialog open onClose={onClose} title="Add a batch found on the shelf">
      <form className="grid gap-3"
        onSubmit={(e) => {
          e.preventDefault();
          run(async () => {
            await api.post(`/api/v1/stocktakes/${id}/count`, form);
            return api.get(`/api/v1/stocktakes/${id}`);
          });
        }}>
        <div className="grid gap-1.5">
          <Label htmlFor="found-product">Product</Label>
          <select id="found-product" className={selectClass} value={form.variant} onChange={set("variant")}>
            {products.map(([variant, name]) => (
              <option key={variant} value={variant}>{name}</option>
            ))}
          </select>
        </div>
        <FormField id="found-number" label="Batch number" required maxLength={60}
          value={form.batch_number} onChange={set("batch_number")} />
        <FormField id="found-expiry" label="Expiry date" type="date" required
          value={form.expiry_date} onChange={set("expiry_date")} />
        <FormField id="found-counted" label="Counted quantity" inputMode="decimal" required
          value={form.counted} onChange={set("counted")} />
        <FormError>{error}</FormError>
        <div className="flex gap-2">
          <Button type="submit" size="sm" disabled={busy}>{busy ? "Saving…" : "Add to the count"}</Button>
          <Button type="button" size="sm" variant="outline" onClick={onClose}>Close</Button>
        </div>
      </form>
    </Dialog>
  );
}
