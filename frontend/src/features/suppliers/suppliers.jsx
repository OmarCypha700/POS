"use client";

import { Dialog } from "@/components/dialog";
import { Ban, CheckCheck, Eye, PackageCheck, Send } from "lucide-react";
import { useCallback, useEffect, useState } from "react";

import { Breadcrumbs } from "@/components/breadcrumbs";
import { DataTable } from "@/components/data-table";
import { FormError, FormField } from "@/components/form-field";
import { Button } from "@/components/ui/button";
import { Label } from "@/components/ui/label";
import { formatMoney } from "@/domain/money";
import { formatQuantity } from "@/features/checkout/cart";
import { expiryText } from "@/features/stock/batch-logic";
import { useBatchesOn } from "@/features/stock/batches-on";
import { ProductSearch } from "@/features/stock/stock";
import { useSync } from "@/features/sync/sync-provider";
import { errorMessage } from "@/lib/errors";
import { api } from "@/services/api/client";

import {
  balanceText,
  cleanLines,
  LEDGER_KIND,
  linesTotal,
  ORDER_STATUS,
  PAYMENT_METHODS,
  rowsFromOrder,
} from "./supplier-logic";

const selectClass = "h-10 rounded-lg border bg-card pl-3 text-sm shadow-xs";
const when = (iso) => (iso ? new Date(iso).toLocaleString() : "—");
const day = (iso) => (iso ? new Date(iso).toLocaleDateString() : "—");
const lineName = (l) => (l.variant_name ? `${l.product_name} (${l.variant_name})` : l.product_name);

function useList(url, version) {
  const [state, setState] = useState({ loading: true });
  useEffect(() => {
    let cancelled = false;
    api.get(url).then(
      (page) => !cancelled && setState({ rows: page.results ?? page }),
      (error) => !cancelled && setState({ error: errorMessage(error) }),
    );
    return () => {
      cancelled = true;
    };
  }, [url, version]);
  return state;
}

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
 * Suppliers, purchase orders and goods received (step 4.7). Back-office work: online only
 * (D9). Payments to suppliers are recorded, not sent.
 */
export function Suppliers() {
  const { till, online } = useSync();
  const permissions = till.context?.permissions ?? [];
  const can = (code) => permissions.includes(code);
  const currency = till.context?.currency ?? "GHS";
  const [chosen, setTab] = useState(null);
  const tab = chosen ?? "suppliers";
  const [version, setVersion] = useState(0);
  const reload = useCallback(() => setVersion((v) => v + 1), []);
  const suppliers = useList("/api/v1/suppliers?page_size=200", version);
  const branches = useList("/api/v1/branches?page_size=200", 0);
  const ctx = {
    can,
    currency,
    reload,
    version,
    suppliers: suppliers.rows ?? [],
    branches: branches.rows ?? [],
    homeBranch: till.context?.branch_id,
  };

  if (!online) {
    return (
      <p className="rounded-xl border border-dashed border-input bg-card/60 px-4 py-10 text-center text-sm text-muted-foreground">
        Suppliers and purchasing need an internet connection. Selling keeps working offline.
      </p>
    );
  }
  return (
    <section className="grid gap-4">
      <h1 className="text-2xl font-semibold sm:text-[1.75rem]">Suppliers</h1>
      <div role="tablist" aria-label="Purchasing" className="flex flex-wrap gap-2">
        {[
          ["suppliers", "Suppliers"],
          ["orders", "Purchase orders"],
          ["receipts", "Goods received"],
        ].map(([key, label]) => (
          <Button key={key} role="tab" size="sm" aria-selected={tab === key}
            variant={tab === key ? "default" : "outline"} onClick={() => setTab(key)}>
            {label}
          </Button>
        ))}
      </div>
      {suppliers.error && <FormError>{suppliers.error}</FormError>}
      {tab === "suppliers" && <SupplierList ctx={ctx} />}
      {tab === "orders" && <Orders ctx={ctx} />}
      {tab === "receipts" && <Receipts ctx={ctx} />}
    </section>
  );
}

// ------------------------------------------------------------------ suppliers

function SupplierList({ ctx }) {
  const [openId, setOpenId] = useState(null);
  const open = ctx.suppliers.find((s) => s.id === openId);
  if (open) return <SupplierDetail supplier={open} ctx={ctx} onBack={() => setOpenId(null)} />;
  const owed = ctx.suppliers.reduce((sum, s) => sum + Math.max(Number(s.balance), 0), 0);
  return (
    <div className="grid gap-4">
      {ctx.can("purchasing.supplier.manage") && <NewSupplier ctx={ctx} />}
      {ctx.suppliers.length > 0 && (
        <p className="text-sm">Owed to suppliers in total: {formatMoney(String(owed), ctx.currency)}</p>
      )}
      <DataTable
        label="Suppliers"
        pageSize={25}
        empty="No suppliers yet."
        onRowClick={(s) => setOpenId(s.id)}
        columns={[
          {
            id: "name",
            header: "Name",
            className: "w-full min-w-32 [overflow-wrap:anywhere]",
            sortValue: (s) => s.name,
            cell: (s) => (
              <>
                <button type="button" onClick={() => setOpenId(s.id)}
                  className="cursor-pointer text-left font-medium underline-offset-4 hover:underline">
                  {s.name}
                </button>
                {!s.is_active && <span className="ml-2 text-xs text-muted-foreground">Archived</span>}
                {s.phone && <span className="block text-muted-foreground sm:hidden">{s.phone}</span>}
              </>
            ),
          },
          { id: "phone", header: "Phone", hideBelow: "sm", className: "whitespace-nowrap", cell: (s) => s.phone },
          {
            id: "balance",
            header: "Balance",
            numeric: true,
            sortValue: (s) => Number(s.balance),
            cell: (s) => (
              <span className={Number(s.balance) > 0 ? "font-medium" : "text-muted-foreground"}>
                {balanceText(s.balance, ctx.currency)}
              </span>
            ),
          },
        ]}
        rows={ctx.suppliers}
        rowKey={(s) => s.id}
        actions={(s) => [{ label: "Open", name: `Open ${s.name}`, icon: Eye, onClick: () => setOpenId(s.id) }]}
      />
    </div>
  );
}

function NewSupplier({ ctx }) {
  const [open, setOpen] = useState(false);
  const { run, error, busy } = useAction(() => {
    setOpen(false);
    ctx.reload();
  });
  return (
    <>
      <Button size="sm" className="justify-self-start" onClick={() => setOpen(true)}>
        Add a supplier
      </Button>
      <Dialog open={open} onClose={() => setOpen(false)} title="Add a supplier" className="w-[min(34rem,calc(100vw-1.5rem))]">
    <form className="grid gap-3 sm:grid-cols-2" aria-label="New supplier"
      onSubmit={(e) => {
        e.preventDefault();
        const v = Object.fromEntries(new FormData(e.currentTarget));
        run(() =>
          api.post("/api/v1/suppliers", {
            name: v.name,
            phone: v.phone,
            address: v.address,
            ...(String(v.opening_balance).trim() ? { opening_balance: v.opening_balance } : {}),
          }),
        );
      }}>
      <FormField id="supplier-name" name="name" label="Name" required />
      <FormField id="supplier-phone" name="phone" label="Phone (optional)" inputMode="tel" />
      <FormField id="supplier-address" name="address" label="Address (optional)" />
      <FormField id="supplier-opening" name="opening_balance" label={`Already owed to them (${ctx.currency}, optional)`}
        inputMode="decimal" hint="What you owe them today, from before you used the app." />
      <div className="sm:col-span-2"><FormError>{error}</FormError></div>
      <div className="flex gap-2">
        <Button type="submit" size="sm" disabled={busy}>{busy ? "Saving…" : "Add supplier"}</Button>
        <Button type="button" size="sm" variant="outline" onClick={() => setOpen(false)}>Close</Button>
      </div>
    </form>
      </Dialog>
    </>
  );
}

function SupplierDetail({ supplier, ctx, onBack }) {
  const ledger = useList(`/api/v1/suppliers/${supplier.id}/ledger`, ctx.version);
  const archive = useAction(ctx.reload);
  return (
    <div className="grid gap-4">
      <Breadcrumbs items={[{ label: "Suppliers", onClick: onBack }, { label: supplier.name }]} />
      <div className="flex flex-wrap items-center gap-3">
        <h2 className="text-lg font-semibold">{supplier.name}</h2>
        <span className="text-sm">{balanceText(supplier.balance, ctx.currency)}</span>
        {ctx.can("purchasing.supplier.manage") && (
          <Button size="sm" variant="outline" className="ml-auto" disabled={archive.busy}
            onClick={() =>
              archive.run(() => api.patch(`/api/v1/suppliers/${supplier.id}`, { is_active: !supplier.is_active }))
            }>
            {supplier.is_active ? "Archive" : "Make active again"}
          </Button>
        )}
      </div>
      <FormError>{archive.error}</FormError>
      {(supplier.phone || supplier.address) && (
        <p className="text-sm text-muted-foreground">{[supplier.phone, supplier.address].filter(Boolean).join(", ")}</p>
      )}
      {ctx.can("purchasing.payment.record") && Number(supplier.balance) > 0 && (
        <RecordPayment supplier={supplier} ctx={ctx} />
      )}
      <h3 className="font-medium">History</h3>
      {ledger.error && <FormError>{ledger.error}</FormError>}
      {ledger.rows && (
        <DataTable
          label={`History with ${supplier.name}`}
          pageSize={25}
          empty="Nothing recorded yet."
          columns={[
            { id: "date", header: "Date", hideBelow: "sm", sortValue: (e) => e.occurred_on, cell: (e) => day(e.occurred_on) },
            {
              id: "what",
              header: "What",
              cell: (e) => (
                <>
                  {LEDGER_KIND[e.kind] ?? e.kind}
                  {e.method && `, ${PAYMENT_METHODS.find((m) => m.value === e.method)?.label ?? e.method}`}
                  {e.reference && <span className="text-muted-foreground">, {e.reference}</span>}
                  <span className="block text-xs text-muted-foreground">
                    <span className="sm:hidden">{day(e.occurred_on)}, </span>
                    by {e.recorded_by}
                    {e.note ? `, ${e.note}` : ""}
                  </span>
                </>
              ),
            },
            {
              id: "amount",
              header: "Amount",
              numeric: true,
              sortValue: (e) => Number(e.amount),
              cell: (e) => (
                <>
                  {formatMoney(e.amount, e.currency)}
                  <span className="block text-xs text-muted-foreground sm:hidden">
                    owed {formatMoney(e.balance_after, e.currency)}
                  </span>
                </>
              ),
            },
            { id: "after", header: "Owed after", numeric: true, hideBelow: "sm", cell: (e) => formatMoney(e.balance_after, e.currency) },
          ]}
          rows={ledger.rows}
          rowKey={(e) => e.id}
        />
      )}
    </div>
  );
}

function RecordPayment({ supplier, ctx }) {
  const { run, error, busy } = useAction(ctx.reload);
  return (
    <form className="grid gap-3 rounded-md bg-muted/40 p-3 sm:grid-cols-4 sm:items-end" aria-label="Record a payment"
      onSubmit={(e) => {
        e.preventDefault();
        const form = e.currentTarget;
        const v = Object.fromEntries(new FormData(form));
        run(async () => {
          const entry = await api.post(`/api/v1/suppliers/${supplier.id}/payments`, {
            amount: v.amount,
            method: v.method,
            reference: v.reference,
          });
          form.reset();
          return entry;
        });
      }}>
      <FormField id="pay-amount" name="amount" label={`Paid (${ctx.currency})`} inputMode="decimal" required />
      <div className="grid gap-1.5">
        <Label htmlFor="pay-method">How</Label>
        <select id="pay-method" name="method" className={selectClass} defaultValue="momo">
          {PAYMENT_METHODS.map((m) => (
            <option key={m.value} value={m.value}>{m.label}</option>
          ))}
        </select>
      </div>
      <FormField id="pay-ref" name="reference" label="Reference (optional)" placeholder="e.g. MoMo ID" />
      <Button type="submit" size="sm" disabled={busy}>{busy ? "Saving…" : "Record payment"}</Button>
      <p className="text-xs text-muted-foreground sm:col-span-4">
        Recorded, not sent: pay the supplier as usual, then record it here.
      </p>
      <div className="sm:col-span-4"><FormError>{error}</FormError></div>
    </form>
  );
}

// ------------------------------------------------------------------ shared line editor

function LineEditor({ rows, setRows, needCost, idPrefix, currency, batches = false }) {
  const add = (product) =>
    setRows((r) =>
      r.some((x) => x.variant === product.variant_id)
        ? r
        : [
            ...r,
            {
              variant: product.variant_id,
              name: product.name,
              quantity: "",
              unit_cost: "",
              track_batches: product.track_batches,
            },
          ],
    );
  const set = (i, key, value) => setRows((r) => r.map((x, j) => (j === i ? { ...x, [key]: value } : x)));
  // The same product again, for a delivery that came in more than one batch.
  const split = (i) =>
    setRows((r) => r.toSpliced(i + 1, 0, { ...r[i], quantity: "", batch_number: "", expiry_date: "" }));
  return (
    <div className="grid gap-2">
      <ProductSearch onPick={add} id={`${idPrefix}-product`} />
      {rows.length > 0 && (
        <ul className="grid gap-2" aria-label="Products">
          {rows.map((row, i) => (
            <li key={`${row.variant}-${i}`} className="flex flex-wrap items-end gap-2 text-sm">
              <span className="min-w-40 flex-1">{row.name}</span>
              <FormField id={`${idPrefix}-qty-${i}`} label="Quantity" inputMode="decimal" value={row.quantity}
                onChange={(e) => set(i, "quantity", e.target.value)} />
              <FormField id={`${idPrefix}-cost-${i}`} inputMode="decimal" value={row.unit_cost}
                label={`Unit cost${needCost && !row.costFromOrder ? "" : " (optional)"}`}
                placeholder={row.agreed_cost ? String(Number(row.agreed_cost)) : ""}
                onChange={(e) => set(i, "unit_cost", e.target.value)} />
              {batches && row.track_batches && (
                <>
                  <FormField id={`${idPrefix}-batch-${i}`} label="Batch number" maxLength={60}
                    value={row.batch_number ?? ""} onChange={(e) => set(i, "batch_number", e.target.value)} />
                  <FormField id={`${idPrefix}-expiry-${i}`} label="Expiry date" type="date"
                    value={row.expiry_date ?? ""} onChange={(e) => set(i, "expiry_date", e.target.value)} />
                  <Button type="button" size="sm" variant="outline" aria-label={`Another batch of ${row.name}`}
                    onClick={() => split(i)}>
                    Another batch
                  </Button>
                </>
              )}
              <Button type="button" size="sm" variant="outline" onClick={() => setRows((r) => r.filter((_, j) => j !== i))}>
                Remove
              </Button>
            </li>
          ))}
        </ul>
      )}
      {rows.length > 0 && <p className="text-sm">Total: {formatMoney(linesTotal(rows), currency)}</p>}
    </div>
  );
}

function SupplierBranch({ ctx, supplier, setSupplier, branch, setBranch, idPrefix }) {
  return (
    <div className="flex flex-wrap gap-3">
      <div className="grid gap-1.5">
        <Label htmlFor={`${idPrefix}-supplier`}>Supplier</Label>
        <select id={`${idPrefix}-supplier`} className={selectClass} value={supplier} onChange={(e) => setSupplier(e.target.value)}>
          <option value="">Choose a supplier</option>
          {ctx.suppliers.filter((s) => s.is_active).map((s) => (
            <option key={s.id} value={s.id}>{s.name}</option>
          ))}
        </select>
      </div>
      <div className="grid gap-1.5">
        <Label htmlFor={`${idPrefix}-branch`}>Deliver to</Label>
        <select id={`${idPrefix}-branch`} className={selectClass} value={branch} onChange={(e) => setBranch(e.target.value)}>
          {ctx.branches.map((b) => (
            <option key={b.id} value={b.id}>{b.name}</option>
          ))}
        </select>
      </div>
    </div>
  );
}

// ------------------------------------------------------------------ purchase orders

function Orders({ ctx }) {
  const list = useList("/api/v1/purchase-orders?page_size=50", ctx.version);
  return (
    <div className="grid gap-4">
      {ctx.can("purchasing.order.manage") && <NewOrder ctx={ctx} />}
      {list.error && <FormError>{list.error}</FormError>}
      {list.rows && <OrderTable orders={list.rows} ctx={ctx} />}
    </div>
  );
}

function NewOrder({ ctx }) {
  const [open, setOpen] = useState(false);
  const [supplier, setSupplier] = useState("");
  const [branch, setBranch] = useState(null);
  const [rows, setRows] = useState([]);
  const [note, setNote] = useState("");
  const branchId = branch ?? ctx.homeBranch ?? ctx.branches[0]?.id ?? "";
  const { run, error, busy, setError } = useAction(() => {
    setRows([]);
    setNote("");
    setOpen(false);
    ctx.reload();
  });
  const submit = (e) => {
    e.preventDefault();
    if (!supplier) return setError("Choose the supplier.");
    const cleaned = cleanLines(rows, { needCost: false });
    if (cleaned.error) return setError(cleaned.error);
    return run(() =>
      api.post("/api/v1/purchase-orders", { supplier, branch: branchId, lines: cleaned.lines, note }),
    );
  };
  return (
    <>
      <Button size="sm" className="justify-self-start" onClick={() => setOpen(true)} disabled={!ctx.suppliers.length}>
        New purchase order
      </Button>
      <Dialog open={open} onClose={() => setOpen(false)} title="New purchase order" className="w-[min(40rem,calc(100vw-1.5rem))]">
    <form onSubmit={submit} className="grid gap-3" aria-label="New purchase order">
      <SupplierBranch ctx={ctx} supplier={supplier} setSupplier={setSupplier} branch={branchId} setBranch={setBranch} idPrefix="po" />
      <LineEditor rows={rows} setRows={setRows} needCost={false} idPrefix="po" currency={ctx.currency} />
      <FormField id="po-note" label="Note (optional)" value={note} onChange={(e) => setNote(e.target.value)} />
      <FormError>{error}</FormError>
      <div className="flex gap-2">
        <Button type="submit" size="sm" disabled={busy}>{busy ? "Saving…" : "Save as draft"}</Button>
        <Button type="button" size="sm" variant="outline" onClick={() => setOpen(false)}>Close</Button>
      </div>
      <p className="text-xs text-muted-foreground">
        A purchase order moves no stock and no money. Send it to the supplier as you usually do, then mark it sent.
      </p>
    </form>
      </Dialog>
    </>
  );
}

const pill = "inline-block whitespace-nowrap rounded-full bg-muted px-2 py-0.5 text-xs font-medium";
const summary = (lines, quantity) => lines.map((l) => `${lineName(l)} × ${formatQuantity(l[quantity])}`).join(", ");

function OrderTable({ orders, ctx }) {
  const [at, setAt] = useState(null); // { id, mode: "receive" | "close" | "cancel" }
  const act = useAction(() => {
    setAt(null);
    ctx.reload();
  });
  const manage = ctx.can("purchasing.order.manage");
  const selected = at ? orders.find((o) => o.id === at.id) : null;
  const toggle = (id, mode) => setAt((c) => (c?.id === id && c.mode === mode ? null : { id, mode }));
  const post = (o, verb, body) => act.run(() => api.post(`/api/v1/purchase-orders/${o.id}/${verb}`, body));
  return (
    <div className="grid gap-2">
      <FormError>{act.error}</FormError>
      <DataTable
        label="Purchase orders"
        pageSize={25}
        empty="No purchase orders yet."
        columns={[
          {
            id: "number",
            header: "Order",
            className: "min-w-32",
            sortValue: (o) => o.number,
            cell: (o) => (
              <>
                <span className="font-medium whitespace-nowrap">{o.number}</span>
                <span className="block text-muted-foreground md:hidden">{o.supplier_name} → {o.branch_name}</span>
                <span className="mt-1 block sm:hidden">
                  <span className={pill}>{ORDER_STATUS[o.status] ?? o.status}</span>
                </span>
              </>
            ),
          },
          {
            id: "supplier",
            header: "Supplier and branch",
            hideBelow: "md",
            sortValue: (o) => o.supplier_name,
            cell: (o) => (
              <>
                {o.supplier_name} → {o.branch_name}
                <span className="line-clamp-2 text-xs text-muted-foreground">{summary(o.lines, "quantity_ordered")}</span>
              </>
            ),
          },
          {
            id: "status",
            header: "Status",
            hideBelow: "sm",
            sortValue: (o) => o.status,
            cell: (o) => <span className={pill}>{ORDER_STATUS[o.status] ?? o.status}</span>,
          },
          {
            id: "total",
            header: "About",
            numeric: true,
            hideBelow: "sm",
            sortValue: (o) => Number(o.estimated_total),
            cell: (o) => (Number(o.estimated_total) > 0 ? formatMoney(o.estimated_total, ctx.currency) : ""),
          },
        ]}
        rows={orders}
        rowKey={(o) => o.id}
        detailsLabel={(o) => `Items on ${o.number}`}
        details={(o) => (
          <div className="grid gap-1 text-sm">
            <ul className="grid gap-0.5">
              {o.lines.map((l) => (
                <li key={l.id}>
                  {lineName(l)}: {formatQuantity(l.quantity_ordered)} ordered
                  {Number(l.quantity_received) > 0 && `, ${formatQuantity(l.quantity_received)} received`}
                  {l.unit_cost && ` at ${formatMoney(l.unit_cost, ctx.currency)}`}
                </li>
              ))}
            </ul>
            {o.note && <p>Note: {o.note}</p>}
            <p className="text-xs text-muted-foreground">
              Created {when(o.created_at)} by {o.created_by_name}
            </p>
          </div>
        )}
        actions={(o) => {
          const open = o.status === "ordered" || o.status === "partly_received";
          const is = (mode) => at?.id === o.id && at.mode === mode;
          return [
            manage && o.status === "draft" && {
              label: "Mark sent to supplier", name: `Mark ${o.number} sent to supplier`, icon: Send, primary: true,
              disabled: act.busy, onClick: () => post(o, "place"),
            },
            open && ctx.can("purchasing.goods.receive") && {
              label: "Receive goods", name: `Receive goods for ${o.number}`, icon: PackageCheck, primary: true,
              active: is("receive"), onClick: () => toggle(o.id, "receive"),
            },
            manage && o.status === "partly_received" && {
              label: "Close", name: `Close ${o.number}`, icon: CheckCheck, active: is("close"),
              onClick: () => toggle(o.id, "close"),
            },
            manage && (o.status === "draft" || o.status === "ordered") && {
              label: "Cancel", name: `Cancel ${o.number}`, icon: Ban, active: is("cancel"),
              onClick: () => toggle(o.id, "cancel"),
            },
          ].filter(Boolean);
        }}
      />
      {selected && at.mode === "receive" && <ReceiveGoods ctx={ctx} order={selected} onDone={() => setAt(null)} />}
      {selected && at.mode !== "receive" && (
        <Dialog open onClose={() => setAt(null)} title={at.mode === "close" ? "Close the order" : "Cancel the order"} description={selected.number}>
          <form key={at.mode} className="grid gap-3"
            onSubmit={(e) => {
              e.preventDefault();
              post(selected, at.mode, { reason: new FormData(e.currentTarget).get("reason") });
            }}>
            <FormField id={`po-reason-${selected.id}`} name="reason"
              label={at.mode === "close" ? "Why is the rest no longer expected?" : "Why cancel? (optional)"}
              required={at.mode === "close"} autoFocus />
            <FormError>{act.error}</FormError>
            <div className="flex gap-2">
              <Button type="submit" variant="outline" disabled={act.busy}>
                {at.mode === "close" ? "Close the order" : "Cancel the order"}
              </Button>
              <Button type="button" variant="ghost" onClick={() => setAt(null)}>Keep it</Button>
            </div>
          </form>
        </Dialog>
      )}
    </div>
  );
}

// ------------------------------------------------------------------ goods received

function Receipts({ ctx }) {
  const list = useList("/api/v1/goods-receipts?page_size=50", ctx.version);
  const [open, setOpen] = useState(false);
  return (
    <div className="grid gap-4">
      {ctx.can("purchasing.goods.receive") && (
        <>
          <Button size="sm" className="justify-self-start" onClick={() => setOpen(true)} disabled={!ctx.suppliers.length}>
            Receive goods without an order
          </Button>
          {open && <ReceiveGoods ctx={ctx} onDone={() => setOpen(false)} />}
        </>
      )}
      {list.error && <FormError>{list.error}</FormError>}
      {list.rows && (
        <DataTable
          label="Goods received"
          pageSize={25}
          empty="No goods received yet."
          columns={[
            {
              id: "number",
              header: "Delivery",
              className: "min-w-32",
              sortValue: (r) => r.number,
              cell: (r) => (
                <>
                  <span className="font-medium whitespace-nowrap">{r.number}</span>
                  <span className="block text-muted-foreground md:hidden">{r.supplier_name} → {r.branch_name}</span>
                </>
              ),
            },
            {
              id: "supplier",
              header: "Supplier and branch",
              hideBelow: "md",
              sortValue: (r) => r.supplier_name,
              cell: (r) => (
                <>
                  {r.supplier_name} → {r.branch_name}
                  <span className="line-clamp-2 text-xs text-muted-foreground">{summary(r.lines, "quantity")}</span>
                </>
              ),
            },
            {
              id: "when",
              header: "Received",
              hideBelow: "sm",
              sortValue: (r) => r.received_at,
              cell: (r) => day(r.received_at),
            },
            {
              id: "total",
              header: "Total",
              numeric: true,
              sortValue: (r) => Number(r.total),
              cell: (r) => <span className="font-medium">{formatMoney(r.total, r.currency)}</span>,
            },
          ]}
          rows={list.rows}
          rowKey={(r) => r.id}
          detailsLabel={(r) => `Items on ${r.number}`}
          details={(r) => (
            <div className="grid gap-1 text-sm">
              <ul className="grid gap-0.5">
                {r.lines.map((l) => (
                  <li key={l.id}>
                    {lineName(l)}: {formatQuantity(l.quantity)} at {formatMoney(l.unit_cost, r.currency)}
                    {l.batch_number && ` · batch ${l.batch_number}, expires ${expiryText(l.expiry_date)}`}
                  </li>
                ))}
              </ul>
              <p className="text-xs text-muted-foreground">
                {r.purchase_order_number && `For ${r.purchase_order_number}. `}
                {r.supplier_invoice_no && `Invoice ${r.supplier_invoice_no}. `}
                Received {when(r.received_at)} by {r.received_by_name}
              </p>
            </div>
          )}
        />
      )}
    </div>
  );
}

function ReceiveGoods({ ctx, order = null, onDone }) {
  const [supplier, setSupplier] = useState(order?.supplier ?? "");
  const [branch, setBranch] = useState(null);
  const [rows, setRows] = useState(() => (order ? rowsFromOrder(order) : []));
  const [invoice, setInvoice] = useState("");
  const [note, setNote] = useState("");
  const branchId = order?.branch ?? branch ?? ctx.homeBranch ?? ctx.branches[0]?.id ?? "";
  const [done, setDone] = useState(null);
  const batches = useBatchesOn();
  const { run, error, busy, setError } = useAction((receipt) => {
    setDone(receipt);
    ctx.reload();
  });
  if (done) {
    return (
      <Dialog open onClose={onDone} title="Goods received">
        <div className="grid gap-3" role="status">
          <p>
            {done.number} recorded: {formatMoney(done.total, done.currency)} added to what you owe {done.supplier_name}, and the
            stock is in {done.branch_name}.
          </p>
          <Button className="justify-self-start" onClick={onDone}>Done</Button>
        </div>
      </Dialog>
    );
  }
  const submit = (e) => {
    e.preventDefault();
    if (!supplier) return setError("Choose the supplier.");
    const cleaned = cleanLines(rows, { needCost: true, batches });
    if (cleaned.error) return setError(cleaned.error);
    return run(() =>
      api.post("/api/v1/goods-receipts", {
        ...(order ? { purchase_order: order.id } : { supplier, branch: branchId }),
        lines: cleaned.lines,
        supplier_invoice_no: invoice,
        note,
      }),
    );
  };
  return (
    <Dialog open onClose={onDone} title={order ? `Receive goods for ${order.number}` : "Receive goods"} className="w-[min(44rem,calc(100vw-1.5rem))]">
    <form onSubmit={submit} className="grid gap-3" aria-label="Receive goods">
      {order ? (
        <p className="text-sm text-muted-foreground">
          From {order.supplier_name} into {order.branch_name}. Change the quantities to what actually arrived; leave the cost
          blank to use the agreed cost.
        </p>
      ) : (
        <SupplierBranch ctx={ctx} supplier={supplier} setSupplier={setSupplier} branch={branchId} setBranch={setBranch} idPrefix="gr" />
      )}
      <LineEditor rows={rows} setRows={setRows} needCost idPrefix={order ? `gr-${order.id}` : "gr"} currency={ctx.currency}
        batches={batches} />
      <div className="flex flex-wrap gap-3">
        <FormField id="gr-invoice" label="Supplier's invoice number (optional)" value={invoice} onChange={(e) => setInvoice(e.target.value)} />
        <div className="flex-1">
          <FormField id="gr-note" label="Note (optional)" value={note} onChange={(e) => setNote(e.target.value)} />
        </div>
      </div>
      <FormError>{error}</FormError>
      <div className="flex gap-2">
        <Button type="submit" size="sm" disabled={busy}>{busy ? "Saving…" : "Record goods received"}</Button>
        <Button type="button" size="sm" variant="outline" onClick={onDone}>Close</Button>
      </div>
      <p className="text-xs text-muted-foreground">
        This adds the stock and what you owe the supplier together. Each product&apos;s cost price becomes the cost you type.
      </p>
    </form>
    </Dialog>
  );
}
