"use client";

import { Trash2 } from "lucide-react";
import { useEffect, useState } from "react";

import { DataTable } from "@/components/data-table";
import { Dialog } from "@/components/dialog";
import { FormError, FormField } from "@/components/form-field";
import { SkeletonTable } from "@/components/skeleton";
import { Button } from "@/components/ui/button";
import { Label } from "@/components/ui/label";
import { formatMoney } from "@/domain/money";
import { formatQuantity } from "@/features/checkout/cart";
import { errorMessage } from "@/lib/errors";
import { api } from "@/services/api/client";

import { useSync } from "@/features/sync/sync-provider";
import { EXPIRY_FILTERS, expiryStatus, expiryText, MOVEMENT_TEXT, unbatchedText } from "./batch-logic";

const name = (row) => (row.variant_name ? `${row.product_name} (${row.variant_name})` : row.product_name);
const TONES = {
  expired: "font-medium text-destructive",
  soon: "font-medium",
  fine: "text-muted-foreground",
};

/** What each branch holds of each batch, soonest to expire first (doc 30). Online only. */
export function Batches({ branches, can, currency }) {
  const { till, reloadTill } = useSync();
  const soonDays = till.context?.expiring_soon_days ?? 90;
  const [filter, setFilter] = useState("all");
  const [state, setState] = useState({ loading: true });
  const [loose, setLoose] = useState([]);
  const [version, setVersion] = useState(0);
  const [counting, setCounting] = useState(null);
  const [removing, setRemoving] = useState(null);
  const query = EXPIRY_FILTERS.find((f) => f.key === filter).query;
  const branchName = (id) => branches.find((b) => b.id === id)?.name ?? "";

  useEffect(() => {
    let cancelled = false;
    api.get(`/api/v1/stock-batches?page_size=200${query ? `&${query}` : ""}`).then(
      (page) => !cancelled && setState({ rows: page.results, more: Boolean(page.next) }),
      (error) => !cancelled && setState({ error: errorMessage(error) }),
    );
    api.get("/api/v1/stock-batches/unbatched").then(
      (rows) => !cancelled && setLoose(rows),
      () => {},
    );
    return () => {
      cancelled = true;
    };
  }, [query, version]);

  return (
    <div className="grid gap-4">
      <Recall branchName={branchName} />
      <div role="group" aria-label="Show batches" className="flex flex-wrap gap-2">
        {EXPIRY_FILTERS.map((f) => (
          <Button key={f.key} size="sm" aria-pressed={filter === f.key}
            variant={filter === f.key ? "default" : "outline"} onClick={() => setFilter(f.key)}>
            {f.label}
          </Button>
        ))}
      </div>
      {state.loading ? (
        <SkeletonTable />
      ) : state.error ? (
        <FormError>{state.error}</FormError>
      ) : (
        <DataTable
          label="Batches"
          pageSize={25}
          rows={state.rows}
          rowKey={(row) => row.id}
          empty={filter === "all" ? "No batches yet." : "No batches match."}
          columns={[
            {
              id: "product",
              header: "Product",
              className: "min-w-40",
              sortValue: (r) => name(r),
              cell: (r) => (
                <>
                  <span className="font-medium">{name(r)}</span>
                  <span className="block text-muted-foreground">
                    Batch {r.batch_number} · {branchName(r.branch)}
                  </span>
                  <span className="block sm:hidden">Quantity: {formatQuantity(r.on_hand)}</span>
                </>
              ),
            },
            {
              id: "expiry",
              header: "Expires",
              sortValue: (r) => r.expiry_date,
              cell: (r) => {
                const status = expiryStatus(r.days_left, soonDays);
                return (
                  <>
                    <span className="whitespace-nowrap">{expiryText(r.expiry_date)}</span>
                    <span className={`block text-xs ${TONES[status.tone]}`}>{status.text}</span>
                  </>
                );
              },
            },
            {
              id: "quantity",
              header: "Quantity",
              hideBelow: "sm",
              sortValue: (r) => Number(r.on_hand),
              cell: (r) => (
                <>
                  {formatQuantity(r.on_hand)}
                  {r.cost_value && (
                    <span className="block text-xs text-muted-foreground">
                      {formatMoney(r.cost_value, currency)} at cost
                    </span>
                  )}
                </>
              ),
            },
          ]}
          actions={
            can("inventory.stock.adjust")
              ? (r) =>
                  Number(r.on_hand) > 0
                    ? [{ label: "Write off", name: `Write off ${name(r)}, batch ${r.batch_number}`, icon: Trash2, onClick: () => setRemoving(r) }]
                    : []
              : undefined
          }
        />
      )}
      {removing && (
        <WriteOff row={removing} branch={branchName(removing.branch)} onClose={() => setRemoving(null)}
          onSaved={() => {
            setRemoving(null);
            setVersion((v) => v + 1);
            reloadTill(); // the expiry notice is counted on the server
          }} />
      )}
      {state.more && (
        <p className="text-xs text-muted-foreground">Showing the 200 that expire soonest.</p>
      )}
      {loose.length > 0 && (
        <div className="grid gap-2">
          <h2 className="font-semibold">Not in a batch</h2>
          <ul className="divide-y rounded-xl border bg-card">
            {loose.map((row) => (
              <li key={`${row.variant}-${row.branch}`} className="flex flex-wrap items-center gap-2 px-3 py-2 text-sm">
                <span className="min-w-40 flex-1">
                  <span className="font-medium">{name(row)}</span>
                  <span className="block text-muted-foreground">
                    {branchName(row.branch)} · {unbatchedText(row.unbatched)}
                  </span>
                </span>
                {Number(row.unbatched) > 0 && can("inventory.stock.adjust") && (
                  <Button size="sm" variant="outline" aria-label={`Count batches of ${name(row)}`}
                    onClick={() => setCounting(row)}>
                    Count batches
                  </Button>
                )}
              </li>
            ))}
          </ul>
        </div>
      )}
      {counting && (
        <CountBatches row={counting} onClose={() => setCounting(null)}
          onSaved={() => {
            setCounting(null);
            setVersion((v) => v + 1);
          }} />
      )}
    </div>
  );
}

const emptyBatch = () => ({ batch_number: "", expiry_date: "", quantity: "" });

/** The opening count: what is already on the shelf, by batch. The total does not change. */
function CountBatches({ row, onClose, onSaved }) {
  const [batches, setBatches] = useState([emptyBatch()]);
  const [error, setError] = useState("");
  const [busy, setBusy] = useState(false);
  const set = (i, key, value) => setBatches((b) => b.map((x, j) => (j === i ? { ...x, [key]: value } : x)));

  async function submit(event) {
    event.preventDefault();
    if (batches.some((b) => !b.batch_number.trim() || !b.expiry_date || !(Number(b.quantity) > 0))) {
      setError("Give each batch its number, expiry date and quantity.");
      return;
    }
    setBusy(true);
    setError("");
    try {
      await api.post("/api/v1/stock-batches/count", { variant: row.variant, branch: row.branch, batches });
      onSaved();
    } catch (err) {
      setError(errorMessage(err));
      setBusy(false);
    }
  }

  return (
    <Dialog open onClose={onClose} title="Count batches"
      description={`${name(row)}: ${unbatchedText(row.unbatched)}`} className="w-[min(40rem,calc(100vw-1.5rem))]">
      <form onSubmit={submit} className="grid gap-3" aria-label="Count batches">
        {batches.map((batch, i) => (
          <div key={i} className="flex flex-wrap items-end gap-2">
            <FormField id={`count-number-${i}`} label="Batch number" value={batch.batch_number} maxLength={60}
              onChange={(e) => set(i, "batch_number", e.target.value)} />
            <FormField id={`count-expiry-${i}`} label="Expiry date" type="date" value={batch.expiry_date}
              onChange={(e) => set(i, "expiry_date", e.target.value)} />
            <FormField id={`count-quantity-${i}`} label="Quantity" inputMode="decimal" value={batch.quantity}
              onChange={(e) => set(i, "quantity", e.target.value)} />
          </div>
        ))}
        <Button type="button" size="sm" variant="outline" className="justify-self-start"
          onClick={() => setBatches((b) => [...b, emptyBatch()])}>
          Add another batch
        </Button>
        <FormError>{error}</FormError>
        <div className="flex gap-2">
          <Button type="submit" size="sm" disabled={busy}>{busy ? "Saving…" : "Save batches"}</Button>
          <Button type="button" size="sm" variant="outline" onClick={onClose}>Close</Button>
        </div>
      </form>
    </Dialog>
  );
}

/** Taking a batch off the shelf: expired, damaged or gone. */
function WriteOff({ row, branch, onClose, onSaved }) {
  const [quantity, setQuantity] = useState(String(Number(row.on_hand)));
  const [reason, setReason] = useState(row.days_left < 0 ? "expired" : "damaged");
  const [error, setError] = useState("");
  const [busy, setBusy] = useState(false);

  async function submit(event) {
    event.preventDefault();
    if (!(Number(quantity) > 0)) return setError("Type how many to write off.");
    setBusy(true);
    setError("");
    try {
      await api.post("/api/v1/stock-adjustments", {
        variant: row.variant, branch: row.branch, batch: row.batch,
        quantity_change: `-${quantity.trim()}`, reason,
      });
      onSaved();
    } catch (err) {
      setError(errorMessage(err));
      setBusy(false);
    }
  }

  return (
    <Dialog open onClose={onClose} title="Write off"
      description={`${name(row)}, batch ${row.batch_number}, ${branch}`}>
      <form onSubmit={submit} className="grid gap-3" aria-label="Write off">
        <FormField id="writeoff-quantity" label="Quantity" inputMode="decimal" value={quantity}
          hint={`Recorded: ${formatQuantity(row.on_hand)}`} onChange={(e) => setQuantity(e.target.value)} />
        <div className="grid gap-1.5">
          <Label htmlFor="writeoff-reason">Reason</Label>
          <select id="writeoff-reason" value={reason} onChange={(e) => setReason(e.target.value)}
            className="h-10 rounded-lg border bg-card pl-3 text-sm shadow-xs">
            <option value="expired">Expired</option>
            <option value="damaged">Damaged</option>
            <option value="theft">Theft or loss</option>
          </select>
        </div>
        <FormError>{error}</FormError>
        <div className="flex gap-2">
          <Button type="submit" size="sm" disabled={busy}>{busy ? "Saving…" : "Write off"}</Button>
          <Button type="button" size="sm" variant="outline" onClick={onClose}>Close</Button>
        </div>
      </form>
    </Dialog>
  );
}

/** A recall: what is left of a batch number, and everything that happened to it. */
function Recall({ branchName }) {
  const [number, setNumber] = useState("");
  const [found, setFound] = useState(null);
  const [error, setError] = useState("");
  const [busy, setBusy] = useState(false);

  async function search(event) {
    event.preventDefault();
    const wanted = number.trim();
    if (!wanted) return setFound(null);
    setBusy(true);
    setError("");
    try {
      const query = `page_size=200&batch_number=${encodeURIComponent(wanted)}`;
      const [held, moves] = await Promise.all([
        api.get(`/api/v1/stock-batches?${query}`),
        api.get(`/api/v1/stock-movements?${query}`),
      ]);
      setFound({ number: wanted, held: held.results, moves: moves.results, more: Boolean(moves.next) });
    } catch (err) {
      setError(errorMessage(err));
    } finally {
      setBusy(false);
    }
  }

  return (
    <div className="grid gap-2 rounded-xl border bg-card p-3 shadow-card">
      <form onSubmit={search} className="flex flex-wrap items-end gap-2" aria-label="Trace a batch">
        <FormField id="recall-number" label="Trace a batch number" value={number} maxLength={60}
          onChange={(e) => setNumber(e.target.value)} />
        <Button type="submit" size="sm" disabled={busy}>{busy ? "Looking…" : "Trace"}</Button>
        {found && (
          <Button type="button" size="sm" variant="outline" onClick={() => setFound(null)}>Close</Button>
        )}
      </form>
      <FormError>{error}</FormError>
      {found && found.moves.length === 0 && (
        <p className="text-sm text-muted-foreground">Nothing on record for batch {found.number}.</p>
      )}
      {found && found.moves.length > 0 && (
        <div className="grid gap-2 text-sm" aria-live="polite">
          <h3 className="font-semibold">Left of batch {found.number}</h3>
          {found.held.length === 0 ? (
            <p className="text-muted-foreground">None on any shelf.</p>
          ) : (
            <ul>
              {found.held.map((r) => (
                <li key={r.id}>{branchName(r.branch)}: {formatQuantity(r.on_hand)} of {name(r)}</li>
              ))}
            </ul>
          )}
          <h3 className="font-semibold">History</h3>
          <ul className="max-h-72 divide-y overflow-y-auto">
            {found.moves.map((m) => (
              <li key={m.id} className="py-1">
                <span className="font-medium">{MOVEMENT_TEXT[m.reason] ?? m.reason}</span>{" "}
                {Number(m.qty_delta) > 0 ? "+" : ""}{formatQuantity(m.qty_delta)} · {branchName(m.branch)}
                <span className="block text-xs text-muted-foreground">
                  {new Date(m.occurred_at).toLocaleString()} · {m.note}
                </span>
              </li>
            ))}
          </ul>
          {found.more && <p className="text-xs text-muted-foreground">Showing the latest 200.</p>}
        </div>
      )}
    </div>
  );
}
