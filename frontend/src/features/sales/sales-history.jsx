"use client";

import { useCallback, useEffect, useState } from "react";

import { Breadcrumbs } from "@/components/breadcrumbs";
import { FormError } from "@/components/form-field";
import { Button } from "@/components/ui/button";
import { Input } from "@/components/ui/input";
import { Label } from "@/components/ui/label";
import { formatMoney } from "@/domain/money";
import { methodsLabel, PAYMENT_LABELS } from "@/domain/sale";
import { AuditTrailLink } from "@/features/audit/audit-log";
import { formatQuantity } from "@/features/checkout/cart";
import { Receipt, saleTenders } from "@/features/checkout/receipt";
import { useSync } from "@/features/sync/sync-provider";
import { errorMessage } from "@/lib/errors";
import { returnableSale, reversalsOf } from "@/offline/sales/reverse-sale";
import { api } from "@/services/api/client";

import { RefundReceipt, ReversalList, ReverseSale } from "./reverse-sale";

const STATUS = {
  pending: { label: "Not sent yet", className: "bg-highlight/20 text-highlight-foreground dark:text-highlight" },
  synced: { label: "Sent", className: "bg-success/12 text-success" },
  needs_attention: { label: "Needs attention", className: "bg-destructive/10 text-destructive" },
};

function SyncBadge({ status }) {
  const s = STATUS[status] ?? STATUS.pending;
  return <span className={`rounded px-1.5 py-0.5 text-xs font-medium ${s.className}`}>{s.label}</span>;
}

function ReversedBadge({ reversals }) {
  if (!reversals?.length) return null;
  const voided = reversals.some((r) => r.kind === "void");
  return (
    <span className="rounded bg-muted px-1.5 py-0.5 text-xs font-medium">
      {voided ? "Voided" : "Items returned"}
    </span>
  );
}

function useCanReverse() {
  const { till } = useSync();
  return Boolean(till.context?.permissions?.includes("sales.return.create"));
}

/** Sales history: this device's sales (offline) and, for managers, the server's list. */
export function SalesHistory() {
  const { till } = useSync();
  const canSeeAll = till.context?.permissions?.includes("sales.sale.view");
  const canReverse = useCanReverse();
  const [tab, setTab] = useState("device");
  const [found, setFound] = useState(null);

  if (found) {
    return (
      <section className="grid gap-4">
        <SaleCorrections source={found.sale} fromServer={found.fromServer} onClose={() => setFound(null)} />
      </section>
    );
  }
  return (
    <section className="grid gap-4">
      <h1 className="text-2xl font-semibold sm:text-[1.75rem]">Sales</h1>
      {canReverse && <FindReceipt onFound={setFound} />}
      {canSeeAll && (
        <div role="tablist" aria-label="Which sales" className="flex gap-2">
          {[
            ["device", "This device"],
            ["server", "All sales"],
          ].map(([key, label]) => (
            <Button
              key={key}
              role="tab"
              aria-selected={tab === key}
              variant={tab === key ? "default" : "outline"}
              size="sm"
              onClick={() => setTab(key)}
            >
              {label}
            </Button>
          ))}
        </div>
      )}
      {tab === "device" ? <DeviceSales /> : <ServerSales onOpen={setFound} />}
    </section>
  );
}

/**
 * Find a receipt to void or return (D7): this device's sales work offline; any other sale
 * is looked up on the server by its receipt number.
 */
function FindReceipt({ onFound }) {
  const { repo, online } = useSync();
  const [receipt, setReceipt] = useState("");
  const [error, setError] = useState("");
  const [busy, setBusy] = useState(false);

  async function find(event) {
    event.preventDefault();
    const wanted = receipt.trim().toUpperCase();
    if (!wanted) return;
    setError("");
    setBusy(true);
    try {
      const local = (await repo.query("sales")).find((s) => s.receipt_no.toUpperCase() === wanted);
      if (local) {
        onFound({ sale: local, fromServer: false });
        return;
      }
      if (!online) {
        setError("Not a sale from this device. Other tills' sales can be found when online.");
        return;
      }
      const page = await api.get(`/api/v1/sales?receipt_no=${encodeURIComponent(wanted)}`);
      if (!page.results.length) setError(`No sale with receipt ${wanted}.`);
      else onFound({ sale: page.results[0], fromServer: true });
    } catch (err) {
      setError(errorMessage(err));
    } finally {
      setBusy(false);
    }
  }

  return (
    <form className="grid gap-1" onSubmit={find}>
      <Label htmlFor="find-receipt">Void or return: find a receipt</Label>
      <div className="flex gap-2">
        <Input id="find-receipt" value={receipt} onChange={(e) => setReceipt(e.target.value)}
          placeholder="Receipt number, e.g. ACC-R1-1A2B-000012" className="max-w-sm font-mono" />
        <Button type="submit" variant="outline" disabled={busy}>Find</Button>
      </div>
      {error && <FormError>{error}</FormError>}
    </form>
  );
}

/**
 * One sale with its voids and returns, and the Void and Return buttons. `source` is a local
 * sale record or a sale from the server.
 */
function SaleCorrections({ source, fromServer, onClose, receipt = null, onList = onClose }) {
  const { repo, status } = useSync();
  const canReverse = useCanReverse();
  const [local, setLocal] = useState(null);
  const [mode, setMode] = useState(null); // null | "void" | "return" | { reversal, copy }

  const load = useCallback(() => reversalsOf(repo, source.id).then(setLocal), [repo, source.id]);
  useEffect(() => {
    load();
  }, [load, status]);

  if (local === null) return <p className="text-sm text-muted-foreground">Loading…</p>;
  const sale = returnableSale(source, { local, fromServer });
  if (mode && typeof mode === "object") {
    return (
      <RefundReceipt reversal={mode.reversal} copy={mode.copy} onDone={() => setMode(null)} primaryLabel="Back to the sale" />
    );
  }
  if (mode === "void" || mode === "return") {
    return <ReverseSale sale={sale} kind={mode} onCancel={() => setMode(null)} onDone={(r) => setMode({ reversal: r, copy: false })} />;
  }
  return (
    <div className="grid gap-3">
      {onList && <Breadcrumbs items={[{ label: "Sales", onClick: onList }, { label: sale.receipt_no }]} />}
      {receipt ?? (
        <div className="grid gap-1">
          <h2 className="text-xl font-semibold">
            Receipt <span className="font-mono">{sale.receipt_no}</span>
          </h2>
          <ul className="grid gap-0.5 text-sm text-muted-foreground">
            {sale.lines.map((line) => (
              <li key={line.id} className="flex justify-between">
                <span>{line.name} × {formatQuantity(line.quantity)}</span>
                <span>{formatMoney(line.net_total, sale.currency)}</span>
              </li>
            ))}
          </ul>
          <p className="flex justify-between font-medium">
            <span>Total</span>
            <span>{formatMoney(sale.total, sale.currency)}</span>
          </p>
        </div>
      )}
      <ReversalList reversals={local} currency={sale.currency} onOpen={(r) => setMode({ reversal: r, copy: true })} />
      {fromServer && (source.reversals ?? []).length > 0 && (
        <p className="text-sm text-muted-foreground">
          The server has {source.reversals.length} void or return of this sale on record.
        </p>
      )}
      <div className="no-print flex flex-wrap justify-center gap-2">
        {canReverse && sale.nothing_returned && (
          <Button variant="outline" onClick={() => setMode("void")}>Void sale</Button>
        )}
        {canReverse && !sale.fully_returned && (
          <Button variant="outline" onClick={() => setMode("return")}>Return items</Button>
        )}
        {canReverse && sale.fully_returned && (
          <p className="text-sm text-muted-foreground">Everything on this receipt has come back.</p>
        )}
        {onClose && <Button variant="ghost" onClick={onClose}>Back to sales</Button>}
      </div>
    </div>
  );
}

function DeviceSales() {
  const { repo, status } = useSync();
  const [sales, setSales] = useState(null);
  const [reversed, setReversed] = useState(new Map());
  const [open, setOpen] = useState(null);

  useEffect(() => {
    let cancelled = false;
    Promise.all([repo.query("sales"), repo.query("reversals")]).then(([rows, reversals]) => {
      if (cancelled) return;
      const bySale = new Map();
      for (const r of reversals) bySale.set(r.sale_id, [...(bySale.get(r.sale_id) ?? []), r]);
      setReversed(bySale);
      setSales(rows.sort((a, b) => b.device_seq - a.device_seq));
    });
    return () => {
      cancelled = true;
    };
  }, [repo, status, open]);

  if (open) {
    return (
      <SaleCorrections
        source={open}
        fromServer={false}
        onList={() => setOpen(null)}
        receipt={<Receipt sale={open} copy onNewSale={() => setOpen(null)} primaryLabel="Back to sales" />}
      />
    );
  }
  if (sales === null) return <p className="text-sm text-muted-foreground">Loading…</p>;
  if (sales.length === 0) {
    return <p className="rounded-xl border border-dashed border-input bg-card/60 px-4 py-10 text-center text-sm text-muted-foreground">No sales on this device yet.</p>;
  }
  return (
    <ul className="divide-y overflow-hidden rounded-xl border bg-card shadow-card" aria-label="Sales on this device">
      {sales.map((sale) => (
        <li key={sale.id}>
          <button
            type="button"
            onClick={() => setOpen(sale)}
            className="flex w-full flex-wrap items-center gap-x-3 gap-y-1 px-3 py-2 text-left text-sm hover:bg-accent"
          >
            <span className="font-mono">{sale.receipt_no}</span>
            <span className="text-muted-foreground">{new Date(sale.created_at).toLocaleString()}</span>
            <SyncBadge status={sale.sync_status} />
            <ReversedBadge reversals={reversed.get(sale.id)} />
            <span className="text-muted-foreground">{methodsLabel(saleTenders(sale))}</span>
            {sale.conflicts?.length > 0 && (
              <span className="text-xs text-muted-foreground">flagged for manager</span>
            )}
            <span className="ml-auto font-medium">{formatMoney(sale.total, sale.currency)}</span>
          </button>
        </li>
      ))}
    </ul>
  );
}

function ServerSales({ onOpen }) {
  const { online } = useSync();
  const canReverse = useCanReverse();
  const [state, setState] = useState({ loading: true });

  useEffect(() => {
    let cancelled = false;
    Promise.all([api.get("/api/v1/sales?page_size=100"), api.get("/api/v1/registers?page_size=200")]).then(
      ([sales, registers]) => {
        if (cancelled) return;
        const names = new Map(registers.results.map((r) => [r.id, r.name]));
        setState({ loading: false, sales: sales.results, names });
      },
      (error) => !cancelled && setState({ loading: false, error: errorMessage(error) }),
    );
    return () => {
      cancelled = true;
    };
  }, [online]);

  if (state.loading) return <p className="text-sm text-muted-foreground">Loading…</p>;
  if (state.error) return <FormError>{state.error}</FormError>;
  if (state.sales.length === 0) {
    return <p className="rounded-xl border border-dashed border-input bg-card/60 px-4 py-10 text-center text-sm text-muted-foreground">No sales recorded yet.</p>;
  }
  return (
    <ul className="divide-y overflow-hidden rounded-xl border bg-card shadow-card" aria-label="All sales">
      {state.sales.map((sale) => (
        <li key={sale.id} className="px-3 py-2 text-sm">
          <details>
            <summary className="flex cursor-pointer flex-wrap items-center gap-x-3 gap-y-1">
              <span className="font-mono">{sale.receipt_no}</span>
              <span className="text-muted-foreground">{new Date(sale.device_created_at).toLocaleString()}</span>
              <span>{state.names.get(sale.register) ?? "Register"}</span>
              <span className="text-muted-foreground">{methodsLabel(sale.tenders)}</span>
              <ReversedBadge reversals={sale.reversals} />
              <span className="ml-auto font-medium">{formatMoney(sale.total, sale.currency)}</span>
            </summary>
            <ul className="mt-2 grid gap-1 pl-4 text-muted-foreground">
              {sale.lines.map((line) => (
                <li key={line.id} className="flex justify-between">
                  <span>
                    {line.product_name} × {formatQuantity(line.quantity)}
                    {Number(line.returned_quantity ?? 0) > 0 && ` (${formatQuantity(line.returned_quantity)} returned)`}
                  </span>
                  <span>{formatMoney(line.line_total, sale.currency)}</span>
                </li>
              ))}
              {Number(sale.discount_total ?? 0) > 0 && (
                <li className="flex justify-between text-success">
                  <span>Discounts</span>
                  <span>−{formatMoney(sale.discount_total, sale.currency)}</span>
                </li>
              )}
            </ul>
            <ul className="mt-2 grid gap-1 border-t pt-2 pl-4 text-muted-foreground" aria-label="Payments">
              {sale.tenders.map((tender) => (
                <li key={tender.id} className="flex flex-wrap justify-between gap-x-2">
                  <span>
                    {PAYMENT_LABELS[tender.method] ?? tender.method}
                    {tender.reference && `, ref ${tender.reference}`}
                    {tender.verification === "recorded" && (
                      <span className="text-warning">, recorded, not verified</span>
                    )}
                  </span>
                  <span>{formatMoney(tender.amount, sale.currency)}</span>
                </li>
              ))}
            </ul>
            {(sale.reversals ?? []).length > 0 && (
              <ul className="mt-2 grid gap-1 border-t pt-2 pl-4" aria-label="Voids and returns">
                {sale.reversals.map((r) => (
                  <li key={r.id} className="flex flex-wrap justify-between gap-x-2">
                    <span>
                      {r.kind === "void" ? "Voided" : "Returned"}, <span className="font-mono">{r.receipt_no}</span>
                      {", "}{r.reason}
                    </span>
                    <span>−{formatMoney(r.refund_total, sale.currency)}</span>
                  </li>
                ))}
              </ul>
            )}
            <div className="mt-2 flex flex-wrap items-center gap-3 pl-4">
              {canReverse && (
                <Button size="sm" variant="outline" onClick={() => onOpen({ sale, fromServer: true })}>
                  Void or return…
                </Button>
              )}
              <AuditTrailLink targetType="sale" targetId={sale.id} label={`Sale ${sale.receipt_no}`} />
            </div>
          </details>
        </li>
      ))}
    </ul>
  );
}
