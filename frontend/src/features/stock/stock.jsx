"use client";

import { useCallback, useEffect, useState } from "react";

import { Breadcrumbs } from "@/components/breadcrumbs";
import { FormError, FormField } from "@/components/form-field";
import { Button } from "@/components/ui/button";
import { Label } from "@/components/ui/label";
import { formatMoney } from "@/domain/money";
import { formatQuantity } from "@/features/checkout/cart";
import { pickableVariants } from "@/features/products/variant-logic";
import { useSync } from "@/features/sync/sync-provider";
import { errorMessage } from "@/lib/errors";
import { api } from "@/services/api/client";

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
  const tab = chosen ?? "transfers";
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
          ["transfers", "Transfers"],
          ["stocktakes", "Stocktakes"],
        ].map(([key, label]) => (
          <Button key={key} role="tab" size="sm" aria-selected={tab === key}
            variant={tab === key ? "default" : "outline"} onClick={() => setTab(key)}>
            {label}
          </Button>
        ))}
      </div>
      {tab === "transfers" ? (
        <Transfers branches={branches} can={can} homeBranch={till.context?.branch_id} />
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
      {state.loading && <p className="text-sm text-muted-foreground">Loading…</p>}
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
  const { run, error, busy, setError } = useAction((transfer) => {
    setRows([]);
    setNote("");
    setOpen(false);
    onSent(transfer);
  });
  if (!open) {
    return (
      <Button size="sm" className="justify-self-start" onClick={() => setOpen(true)}>
        Send stock to another branch
      </Button>
    );
  }
  const addRow = (product) =>
    setRows((r) =>
      r.some((x) => x.variant === product.variant_id)
        ? r
        : [...r, { variant: product.variant_id, name: product.name, quantity: "" }],
    );
  const submit = (event) => {
    event.preventDefault();
    const lines = transferLines(rows);
    if (!to) return setError("Choose the branch to send to.");
    if (!lines.length) return setError("Add at least one product with a quantity.");
    return run(() =>
      api.post("/api/v1/stock-transfers", { from_branch: fromId, to_branch: to, lines, note }),
    );
  };
  return (
    <form onSubmit={submit} className="grid gap-3 rounded-xl border bg-card shadow-card p-3" aria-label="New transfer">
      <h2 className="font-medium">Send stock</h2>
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
            <li key={row.variant} className="flex flex-wrap items-end gap-2 text-sm">
              <span className="min-w-40 flex-1">{row.name}</span>
              <FormField id={`send-qty-${i}`} label="Quantity" inputMode="decimal" value={row.quantity}
                onChange={(e) => setRows((r) => r.map((x, j) => (j === i ? { ...x, quantity: e.target.value } : x)))} />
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
  );
}

function TransferList({ rows, can, onChanged, empty }) {
  if (!rows.length) return <p className="text-sm text-muted-foreground">{empty}</p>;
  return (
    <ul className="grid gap-2" aria-label="Transfers">
      {rows.map((t) => (
        <TransferRow key={t.id} transfer={t} can={can} onChanged={onChanged} />
      ))}
    </ul>
  );
}

function TransferRow({ transfer, can, onChanged }) {
  const [mode, setMode] = useState(null); // null | "receive" | "cancel"
  const t = transfer;
  return (
    <li className="grid gap-2 rounded-xl border bg-card shadow-card p-3 text-sm">
      <div className="flex flex-wrap items-center gap-x-3 gap-y-1">
        <span className="font-medium">{t.number}</span>
        <span>{t.from_branch_name} → {t.to_branch_name}</span>
        <span className="rounded bg-muted px-1.5 text-xs">{TRANSFER_STATUS[t.status] ?? t.status}</span>
        <span className="text-xs text-muted-foreground">sent {when(t.sent_at)} by {t.sent_by_name}</span>
        {t.status === "sent" && (
          <span className="ml-auto flex gap-1">
            {can("inventory.transfer.receive") && (
              <Button size="sm" onClick={() => setMode(mode === "receive" ? null : "receive")}>Receive</Button>
            )}
            {can("inventory.transfer.send") && (
              <Button size="sm" variant="outline" onClick={() => setMode(mode === "cancel" ? null : "cancel")}>
                Call back
              </Button>
            )}
          </span>
        )}
      </div>
      <ul className="grid gap-0.5 text-muted-foreground">
        {t.lines.map((l) => (
          <li key={l.id}>
            {productLabel(l)}: {formatQuantity(l.quantity_sent)} sent
            {l.quantity_received != null && `, ${formatQuantity(l.quantity_received)} received`}
            {l.shortfall && Number(l.shortfall) > 0 && (
              <span className="font-medium text-destructive"> ({formatQuantity(l.shortfall)} missing)</span>
            )}
          </li>
        ))}
      </ul>
      {t.note && <p className="text-xs">Note: {t.note}</p>}
      {t.status === "received" && (
        <p className="text-xs text-muted-foreground">
          Received {when(t.received_at)} by {t.received_by_name}{t.receive_note ? ` — ${t.receive_note}` : ""}
        </p>
      )}
      {t.status === "cancelled" && <p className="text-xs text-muted-foreground">Called back: {t.receive_note}</p>}
      {mode === "receive" && <ReceiveForm transfer={t} onDone={onChanged} />}
      {mode === "cancel" && <CancelTransfer transfer={t} onDone={onChanged} />}
    </li>
  );
}

function ReceiveForm({ transfer, onDone }) {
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
    <form onSubmit={submit} className="grid gap-3 rounded-md bg-muted/40 p-3" aria-label={`Receive ${transfer.number}`}>
      <p className="text-xs text-muted-foreground">Count what arrived. Leave a line blank if it all arrived.</p>
      {transfer.lines.map((l) => (
        <FormField key={l.id} id={`recv-${l.id}`} label={`${productLabel(l)} (sent ${formatQuantity(l.quantity_sent)})`}
          inputMode="decimal" placeholder={formatQuantity(l.quantity_sent)} value={entered[l.id] ?? ""}
          onChange={(e) => setEntered((x) => ({ ...x, [l.id]: e.target.value }))} />
      ))}
      <FormField id={`recv-note-${transfer.id}`} label={plan.short.length ? "What happened to the missing items?" : "Note (optional)"}
        value={note} onChange={(e) => setNote(e.target.value)} required={plan.short.length > 0} />
      <FormError>{error}</FormError>
      <Button type="submit" size="sm" disabled={busy} className="justify-self-start">
        {busy ? "Saving…" : "Receive into stock"}
      </Button>
    </form>
  );
}

function CancelTransfer({ transfer, onDone }) {
  const [reason, setReason] = useState("");
  const { run, error, busy } = useAction(onDone);
  return (
    <form className="grid gap-3 rounded-md bg-muted/40 p-3"
      onSubmit={(e) => {
        e.preventDefault();
        run(() => api.post(`/api/v1/stock-transfers/${transfer.id}/cancel`, { reason }));
      }}>
      <FormField id={`cancel-${transfer.id}`} label="Why is it called back?" value={reason}
        onChange={(e) => setReason(e.target.value)} required hint="The stock goes back into the sending branch." />
      <FormError>{error}</FormError>
      <Button type="submit" size="sm" variant="outline" disabled={busy} className="justify-self-start">
        {busy ? "Saving…" : "Call back the transfer"}
      </Button>
    </form>
  );
}

// ------------------------------------------------------------------ stocktakes

function Stocktakes({ branches, can, homeBranch, currency }) {
  const [rows, setRows] = useState(null);
  const [error, setError] = useState("");
  const [openId, setOpenId] = useState(null);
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
  return (
    <div className="grid gap-4">
      {can("inventory.stock.adjust") && (
        <StartStocktake branches={branches} homeBranch={homeBranch} onStarted={(t) => setOpenId(t.id)} />
      )}
      <FormError>{error}</FormError>
      {rows === null && !error && <p className="text-sm text-muted-foreground">Loading…</p>}
      {rows?.length === 0 && <p className="text-sm text-muted-foreground">No stocktakes yet.</p>}
      {rows?.length > 0 && (
        <ul className="grid gap-2" aria-label="Stocktakes">
          {rows.map((t) => (
            <li key={t.id} className="flex flex-wrap items-center gap-x-3 gap-y-1 rounded-xl border bg-card shadow-card p-3 text-sm">
              <span className="font-medium">{t.number}</span>
              <span>{t.branch_name}</span>
              <span className="rounded bg-muted px-1.5 text-xs">{STOCKTAKE_STATUS[t.status] ?? t.status}</span>
              <span className="text-xs text-muted-foreground">
                {t.totals.lines_counted} of {t.totals.lines_total} counted, {t.totals.lines_different} differ
              </span>
              <span className="text-xs text-muted-foreground">started {when(t.created_at)} by {t.started_by_name}</span>
              <Button size="sm" variant="outline" className="ml-auto" onClick={() => setOpenId(t.id)}>
                Open
              </Button>
            </li>
          ))}
        </ul>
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
  const { run, error, busy } = useAction((result) => result && setTake(result));
  const load = useCallback(() => api.get(`/api/v1/stocktakes/${id}`).then(setTake), [id]);
  useEffect(() => {
    load().catch(() => {});
  }, [load]);

  if (!take) return <p className="text-sm text-muted-foreground">Loading…</p>;
  const counting = take.status === "counting";
  const waiting = take.status === "waiting_approval";
  const totals = take.totals;
  const act = (verb, body = {}) => run(() => api.post(`/api/v1/stocktakes/${id}/${verb}`, body));
  const saveCount = async (line, value) => {
    const text = value.trim();
    if (text === (line.counted == null ? "" : String(Number(line.counted)))) return;
    await run(async () => {
      await api.post(`/api/v1/stocktakes/${id}/count`, { variant: line.variant, counted: text === "" ? null : text });
      return api.get(`/api/v1/stocktakes/${id}`);
    });
  };
  const lines = filterSheet(take.lines, search, { uncountedFirst: counting });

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
      <table className="w-full text-sm">
        <thead>
          <tr className="border-b text-left text-xs text-muted-foreground">
            <th className="py-1 pr-2 font-normal">Product</th>
            <th className="py-1 pr-2 font-normal">Counted</th>
            <th className="py-1 pr-2 font-normal">Recorded</th>
            <th className="py-1 font-normal">Difference</th>
          </tr>
        </thead>
        <tbody>
          {lines.map((line) => {
            const diff = differenceText(line);
            return (
              <tr key={line.id} className="border-b">
                <td className="py-1.5 pr-2">
                  {productLabel(line)}
                  {line.sku && <span className="ml-1 font-mono text-xs text-muted-foreground">{line.sku}</span>}
                </td>
                <td className="py-1.5 pr-2">
                  {counting && can("inventory.stock.adjust") ? (
                    <input aria-label={`Counted ${productLabel(line)}`} inputMode="decimal"
                      defaultValue={line.counted == null ? "" : String(Number(line.counted))}
                      key={`${line.id}-${line.counted}`}
                      onBlur={(e) => saveCount(line, e.target.value)}
                      onKeyDown={(e) => e.key === "Enter" && e.currentTarget.blur()}
                      className="h-8 w-24 rounded-lg border border-input bg-card shadow-xs px-2" />
                  ) : line.counted == null ? "—" : formatQuantity(line.counted)}
                </td>
                <td className="py-1.5 pr-2 text-muted-foreground">
                  {line.expected == null ? "—" : formatQuantity(line.expected)}
                </td>
                <td className={`py-1.5 ${diff && diff !== "0" ? "font-medium text-destructive" : ""}`}>
                  {diff || "—"}
                </td>
              </tr>
            );
          })}
        </tbody>
      </table>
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
