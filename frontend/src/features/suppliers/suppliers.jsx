"use client";

import { useCallback, useEffect, useState } from "react";

import { Breadcrumbs } from "@/components/breadcrumbs";
import { FormError, FormField } from "@/components/form-field";
import { Button } from "@/components/ui/button";
import { Label } from "@/components/ui/label";
import { formatMoney } from "@/domain/money";
import { formatQuantity } from "@/features/checkout/cart";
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
      {ctx.suppliers.length === 0 && <p className="text-sm text-muted-foreground">No suppliers yet.</p>}
      <ul className="divide-y overflow-hidden rounded-xl border bg-card shadow-card" aria-label="Suppliers">
        {ctx.suppliers.map((s) => (
          <li key={s.id} className="flex flex-wrap items-center gap-x-3 gap-y-1 px-3 py-2 text-sm">
            <span className="font-medium">{s.name}</span>
            {!s.is_active && <span className="text-xs text-muted-foreground">(archived)</span>}
            {s.phone && <span className="text-muted-foreground">{s.phone}</span>}
            <span className={Number(s.balance) > 0 ? "font-medium" : "text-muted-foreground"}>
              {balanceText(s.balance, ctx.currency)}
            </span>
            <Button size="sm" variant="outline" className="ml-auto" onClick={() => setOpenId(s.id)}>
              Open
            </Button>
          </li>
        ))}
      </ul>
    </div>
  );
}

function NewSupplier({ ctx }) {
  const [open, setOpen] = useState(false);
  const { run, error, busy } = useAction(() => {
    setOpen(false);
    ctx.reload();
  });
  if (!open) {
    return (
      <Button size="sm" className="justify-self-start" onClick={() => setOpen(true)}>
        Add a supplier
      </Button>
    );
  }
  return (
    <form className="grid gap-3 rounded-xl border bg-card shadow-card p-3 sm:grid-cols-2" aria-label="New supplier"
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
      {ledger.rows?.length === 0 && <p className="text-sm text-muted-foreground">Nothing recorded yet.</p>}
      {ledger.rows?.length > 0 && (
        <table className="w-full text-sm">
          <thead>
            <tr className="border-b text-left text-xs text-muted-foreground">
              <th className="py-1 pr-2 font-normal">Date</th>
              <th className="py-1 pr-2 font-normal">What</th>
              <th className="py-1 pr-2 text-right font-normal">Amount</th>
              <th className="py-1 text-right font-normal">Owed after</th>
            </tr>
          </thead>
          <tbody>
            {ledger.rows.map((e) => (
              <tr key={e.id} className="border-b align-top">
                <td className="py-1.5 pr-2">{day(e.occurred_on)}</td>
                <td className="py-1.5 pr-2">
                  {LEDGER_KIND[e.kind] ?? e.kind}
                  {e.method && `, ${PAYMENT_METHODS.find((m) => m.value === e.method)?.label ?? e.method}`}
                  {e.reference && <span className="text-muted-foreground">, {e.reference}</span>}
                  <div className="text-xs text-muted-foreground">by {e.recorded_by}{e.note ? `, ${e.note}` : ""}</div>
                </td>
                <td className="py-1.5 pr-2 text-right">{formatMoney(e.amount, e.currency)}</td>
                <td className="py-1.5 text-right">{formatMoney(e.balance_after, e.currency)}</td>
              </tr>
            ))}
          </tbody>
        </table>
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

function LineEditor({ rows, setRows, needCost, idPrefix, currency }) {
  const add = (product) =>
    setRows((r) =>
      r.some((x) => x.variant === product.variant_id)
        ? r
        : [...r, { variant: product.variant_id, name: product.name, quantity: "", unit_cost: "" }],
    );
  const set = (i, key, value) => setRows((r) => r.map((x, j) => (j === i ? { ...x, [key]: value } : x)));
  return (
    <div className="grid gap-2">
      <ProductSearch onPick={add} id={`${idPrefix}-product`} />
      {rows.length > 0 && (
        <ul className="grid gap-2" aria-label="Products">
          {rows.map((row, i) => (
            <li key={row.variant} className="flex flex-wrap items-end gap-2 text-sm">
              <span className="min-w-40 flex-1">{row.name}</span>
              <FormField id={`${idPrefix}-qty-${i}`} label="Quantity" inputMode="decimal" value={row.quantity}
                onChange={(e) => set(i, "quantity", e.target.value)} />
              <FormField id={`${idPrefix}-cost-${i}`} inputMode="decimal" value={row.unit_cost}
                label={`Unit cost${needCost && !row.costFromOrder ? "" : " (optional)"}`}
                placeholder={row.agreed_cost ? String(Number(row.agreed_cost)) : ""}
                onChange={(e) => set(i, "unit_cost", e.target.value)} />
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
      {list.rows?.length === 0 && <p className="text-sm text-muted-foreground">No purchase orders yet.</p>}
      {list.rows?.length > 0 && (
        <ul className="grid gap-2" aria-label="Purchase orders">
          {list.rows.map((o) => (
            <OrderRow key={o.id} order={o} ctx={ctx} />
          ))}
        </ul>
      )}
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
  if (!open) {
    return (
      <Button size="sm" className="justify-self-start" onClick={() => setOpen(true)} disabled={!ctx.suppliers.length}>
        New purchase order
      </Button>
    );
  }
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
    <form onSubmit={submit} className="grid gap-3 rounded-xl border bg-card shadow-card p-3" aria-label="New purchase order">
      <h2 className="font-medium">New purchase order</h2>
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
  );
}

function OrderRow({ order, ctx }) {
  const [mode, setMode] = useState(null); // null | "receive" | "close" | "cancel"
  const act = useAction(ctx.reload);
  const o = order;
  const manage = ctx.can("purchasing.order.manage");
  const open = o.status === "ordered" || o.status === "partly_received";
  const post = (verb, body) => act.run(() => api.post(`/api/v1/purchase-orders/${o.id}/${verb}`, body));
  return (
    <li className="grid gap-2 rounded-xl border bg-card shadow-card p-3 text-sm">
      <div className="flex flex-wrap items-center gap-x-3 gap-y-1">
        <span className="font-medium">{o.number}</span>
        <span>{o.supplier_name} → {o.branch_name}</span>
        <span className="rounded bg-muted px-1.5 text-xs">{ORDER_STATUS[o.status] ?? o.status}</span>
        {Number(o.estimated_total) > 0 && (
          <span className="text-xs text-muted-foreground">about {formatMoney(o.estimated_total, ctx.currency)}</span>
        )}
        <span className="text-xs text-muted-foreground">created {when(o.created_at)} by {o.created_by_name}</span>
        <span className="ml-auto flex flex-wrap gap-1">
          {manage && o.status === "draft" && (
            <Button size="sm" disabled={act.busy} onClick={() => post("place")}>Mark sent to supplier</Button>
          )}
          {open && ctx.can("purchasing.goods.receive") && (
            <Button size="sm" onClick={() => setMode(mode === "receive" ? null : "receive")}>Receive goods</Button>
          )}
          {manage && o.status === "partly_received" && (
            <Button size="sm" variant="outline" onClick={() => setMode(mode === "close" ? null : "close")}>Close</Button>
          )}
          {manage && (o.status === "draft" || o.status === "ordered") && (
            <Button size="sm" variant="outline" onClick={() => setMode(mode === "cancel" ? null : "cancel")}>Cancel</Button>
          )}
        </span>
      </div>
      <ul className="grid gap-0.5 text-muted-foreground">
        {o.lines.map((l) => (
          <li key={l.id}>
            {lineName(l)}: {formatQuantity(l.quantity_ordered)} ordered
            {Number(l.quantity_received) > 0 && `, ${formatQuantity(l.quantity_received)} received`}
            {l.unit_cost && ` at ${formatMoney(l.unit_cost, ctx.currency)}`}
          </li>
        ))}
      </ul>
      {o.note && <p className="text-xs">Note: {o.note}</p>}
      <FormError>{act.error}</FormError>
      {mode === "receive" && <ReceiveGoods ctx={ctx} order={o} onDone={() => setMode(null)} />}
      {(mode === "close" || mode === "cancel") && (
        <form className="flex flex-wrap items-end gap-2 rounded-md bg-muted/40 p-3"
          onSubmit={(e) => {
            e.preventDefault();
            post(mode, { reason: new FormData(e.currentTarget).get("reason") });
          }}>
          <FormField id={`po-reason-${o.id}`} name="reason"
            label={mode === "close" ? "Why is the rest no longer expected?" : "Why cancel? (optional)"}
            required={mode === "close"} />
          <Button type="submit" size="sm" variant="outline" disabled={act.busy}>
            {mode === "close" ? "Close the order" : "Cancel the order"}
          </Button>
        </form>
      )}
    </li>
  );
}

// ------------------------------------------------------------------ goods received

function Receipts({ ctx }) {
  const list = useList("/api/v1/goods-receipts?page_size=50", ctx.version);
  const [open, setOpen] = useState(false);
  return (
    <div className="grid gap-4">
      {ctx.can("purchasing.goods.receive") &&
        (open ? (
          <ReceiveGoods ctx={ctx} onDone={() => setOpen(false)} />
        ) : (
          <Button size="sm" className="justify-self-start" onClick={() => setOpen(true)} disabled={!ctx.suppliers.length}>
            Receive goods without an order
          </Button>
        ))}
      {list.error && <FormError>{list.error}</FormError>}
      {list.rows?.length === 0 && <p className="text-sm text-muted-foreground">No goods received yet.</p>}
      {list.rows?.length > 0 && (
        <ul className="grid gap-2" aria-label="Goods received">
          {list.rows.map((r) => (
            <li key={r.id} className="grid gap-1 rounded-xl border bg-card shadow-card p-3 text-sm">
              <div className="flex flex-wrap items-center gap-x-3 gap-y-1">
                <span className="font-medium">{r.number}</span>
                <span>{r.supplier_name} → {r.branch_name}</span>
                <span className="font-medium">{formatMoney(r.total, r.currency)}</span>
                {r.purchase_order_number && <span className="text-xs text-muted-foreground">for {r.purchase_order_number}</span>}
                {r.supplier_invoice_no && <span className="text-xs text-muted-foreground">invoice {r.supplier_invoice_no}</span>}
                <span className="text-xs text-muted-foreground">{when(r.received_at)} by {r.received_by_name}</span>
              </div>
              <ul className="text-muted-foreground">
                {r.lines.map((l) => (
                  <li key={l.id}>
                    {lineName(l)}: {formatQuantity(l.quantity)} at {formatMoney(l.unit_cost, r.currency)}
                  </li>
                ))}
              </ul>
            </li>
          ))}
        </ul>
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
  const { run, error, busy, setError } = useAction((receipt) => {
    setDone(receipt);
    ctx.reload();
  });
  if (done) {
    return (
      <div className="grid gap-2 rounded-md bg-muted/40 p-3 text-sm" role="status">
        <p>
          {done.number} recorded: {formatMoney(done.total, done.currency)} added to what you owe {done.supplier_name}, and the
          stock is in {done.branch_name}.
        </p>
        <Button size="sm" variant="outline" className="justify-self-start" onClick={onDone}>Done</Button>
      </div>
    );
  }
  const submit = (e) => {
    e.preventDefault();
    if (!supplier) return setError("Choose the supplier.");
    const cleaned = cleanLines(rows, { needCost: true });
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
    <form onSubmit={submit} className="grid gap-3 rounded-xl border bg-card shadow-card p-3" aria-label="Receive goods">
      <h2 className="font-medium">{order ? `Receive goods for ${order.number}` : "Receive goods"}</h2>
      {order ? (
        <p className="text-sm text-muted-foreground">
          From {order.supplier_name} into {order.branch_name}. Change the quantities to what actually arrived; leave the cost
          blank to use the agreed cost.
        </p>
      ) : (
        <SupplierBranch ctx={ctx} supplier={supplier} setSupplier={setSupplier} branch={branchId} setBranch={setBranch} idPrefix="gr" />
      )}
      <LineEditor rows={rows} setRows={setRows} needCost idPrefix={order ? `gr-${order.id}` : "gr"} currency={ctx.currency} />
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
  );
}
