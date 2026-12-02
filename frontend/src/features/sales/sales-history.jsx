"use client";

import { useEffect, useState } from "react";

import { FormError } from "@/components/form-field";
import { Button } from "@/components/ui/button";
import { formatMoney } from "@/domain/money";
import { methodsLabel, PAYMENT_LABELS } from "@/domain/sale";
import { formatQuantity } from "@/features/checkout/cart";
import { Receipt, saleTenders } from "@/features/checkout/receipt";
import { useSync } from "@/features/sync/sync-provider";
import { errorMessage } from "@/lib/errors";
import { api } from "@/services/api/client";

const STATUS = {
  pending: { label: "Not sent yet", className: "bg-amber-100 text-amber-900 dark:bg-amber-950 dark:text-amber-200" },
  synced: { label: "Sent", className: "bg-emerald-100 text-emerald-900 dark:bg-emerald-950 dark:text-emerald-200" },
  needs_attention: { label: "Needs attention", className: "bg-red-100 text-red-900 dark:bg-red-950 dark:text-red-200" },
};

function SyncBadge({ status }) {
  const s = STATUS[status] ?? STATUS.pending;
  return <span className={`rounded px-1.5 py-0.5 text-xs font-medium ${s.className}`}>{s.label}</span>;
}

/** Sales history: this device's sales (offline) and, for managers, the server's list. */
export function SalesHistory() {
  const { till } = useSync();
  const canSeeAll = till.context?.permissions?.includes("sales.sale.view");
  const [tab, setTab] = useState("device");

  return (
    <section className="grid gap-4">
      <h1 className="text-2xl font-semibold">Sales</h1>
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
      {tab === "device" ? <DeviceSales /> : <ServerSales />}
    </section>
  );
}

function DeviceSales() {
  const { repo, status } = useSync();
  const [sales, setSales] = useState(null);
  const [open, setOpen] = useState(null);

  useEffect(() => {
    let cancelled = false;
    repo.query("sales").then((rows) => {
      if (!cancelled) setSales(rows.sort((a, b) => b.device_seq - a.device_seq));
    });
    return () => {
      cancelled = true;
    };
  }, [repo, status]);

  if (open) return <Receipt sale={open} onNewSale={() => setOpen(null)} primaryLabel="Back to sales" />;
  if (sales === null) return <p className="text-sm text-muted-foreground">Loading…</p>;
  if (sales.length === 0) {
    return <p className="rounded-md border px-3 py-6 text-center text-sm text-muted-foreground">No sales on this device yet.</p>;
  }
  return (
    <ul className="divide-y rounded-md border" aria-label="Sales on this device">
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

function ServerSales() {
  const { online } = useSync();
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
    return <p className="rounded-md border px-3 py-6 text-center text-sm text-muted-foreground">No sales recorded yet.</p>;
  }
  return (
    <ul className="divide-y rounded-md border" aria-label="All sales">
      {state.sales.map((sale) => (
        <li key={sale.id} className="px-3 py-2 text-sm">
          <details>
            <summary className="flex cursor-pointer flex-wrap items-center gap-x-3 gap-y-1">
              <span className="font-mono">{sale.receipt_no}</span>
              <span className="text-muted-foreground">{new Date(sale.device_created_at).toLocaleString()}</span>
              <span>{state.names.get(sale.register) ?? "Register"}</span>
              <span className="text-muted-foreground">{methodsLabel(sale.tenders)}</span>
              <span className="ml-auto font-medium">{formatMoney(sale.total, sale.currency)}</span>
            </summary>
            <ul className="mt-2 grid gap-1 pl-4 text-muted-foreground">
              {sale.lines.map((line) => (
                <li key={line.id} className="flex justify-between">
                  <span>
                    {line.product_name} × {formatQuantity(line.quantity)}
                  </span>
                  <span>{formatMoney(line.line_total, sale.currency)}</span>
                </li>
              ))}
            </ul>
            <ul className="mt-2 grid gap-1 border-t pt-2 pl-4 text-muted-foreground" aria-label="Payments">
              {sale.tenders.map((tender) => (
                <li key={tender.id} className="flex flex-wrap justify-between gap-x-2">
                  <span>
                    {PAYMENT_LABELS[tender.method] ?? tender.method}
                    {tender.reference && ` · ref ${tender.reference}`}
                    {tender.verification === "recorded" && (
                      <span className="text-amber-700 dark:text-amber-400"> · recorded, not verified</span>
                    )}
                  </span>
                  <span>{formatMoney(tender.amount, sale.currency)}</span>
                </li>
              ))}
            </ul>
          </details>
        </li>
      ))}
    </ul>
  );
}
