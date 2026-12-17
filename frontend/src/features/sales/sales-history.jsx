"use client";

import { SkeletonCard, SkeletonTable } from "@/components/skeleton";
import { DetailScreenSkeleton } from "@/components/skeleton-screens";
import { Eye, History, Undo2 } from "lucide-react";
import { useCallback, useEffect, useState } from "react";

import { Breadcrumbs } from "@/components/breadcrumbs";
import { DataTable } from "@/components/data-table";
import { FormError } from "@/components/form-field";
import { Button } from "@/components/ui/button";
import { Input } from "@/components/ui/input";
import { Label } from "@/components/ui/label";
import { formatMoney } from "@/domain/money";
import { methodsLabel, PAYMENT_LABELS } from "@/domain/sale";
import { trailHref } from "@/features/audit/audit-logic";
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

  if (local === null) return <SkeletonCard lines={3} />;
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
  if (sales === null) return <SkeletonTable rows={4} columns={4} />;
  const flags = (sale) => (
    <span className="flex flex-wrap items-center gap-1">
      <SyncBadge status={sale.sync_status} />
      <ReversedBadge reversals={reversed.get(sale.id)} />
      {sale.conflicts?.length > 0 && <span className="text-xs text-muted-foreground">flagged for manager</span>}
    </span>
  );
  return (
    <DataTable
      label="Sales on this device"
      pageSize={25}
      empty="No sales on this device yet."
      onRowClick={setOpen}
      columns={[
        {
          id: "receipt",
          header: "Receipt",
          className: "min-w-32 [overflow-wrap:anywhere]",
          sortValue: (sale) => sale.receipt_no,
          cell: (sale) => (
            <>
              <button type="button" onClick={() => setOpen(sale)}
                className="cursor-pointer text-left font-mono underline-offset-4 hover:underline">
                {sale.receipt_no}
              </button>
              <span className="block text-xs text-muted-foreground md:hidden">
                {new Date(sale.created_at).toLocaleString()}
              </span>
              <span className="mt-1 block sm:hidden">{flags(sale)}</span>
            </>
          ),
        },
        {
          id: "when",
          header: "When",
          hideBelow: "md",
          sortValue: (sale) => sale.created_at,
          cell: (sale) => new Date(sale.created_at).toLocaleString(),
        },
        { id: "status", header: "Status", hideBelow: "sm", sortValue: (sale) => sale.sync_status, cell: flags },
        { id: "paid", header: "Paid by", hideBelow: "lg", cell: (sale) => methodsLabel(saleTenders(sale)) },
        {
          id: "total",
          header: "Total",
          numeric: true,
          sortValue: (sale) => Number(sale.total),
          cell: (sale) => <span className="font-medium">{formatMoney(sale.total, sale.currency)}</span>,
        },
      ]}
      rows={sales}
      rowKey={(sale) => sale.id}
      actions={(sale) => [{ label: "Open", name: `Open ${sale.receipt_no}`, icon: Eye, onClick: () => setOpen(sale) }]}
    />
  );
}

function ServerSales({ onOpen }) {
  const { online } = useSync();
  const { till: current } = useSync();
  const canHistory = Boolean(current.context?.permissions?.includes("audit.event.view"));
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

  if (state.loading) return <DetailScreenSkeleton rows={3} />;
  if (state.error) return <FormError>{state.error}</FormError>;
  const till = (sale) => state.names.get(sale.register) ?? "Register";
  return (
    <DataTable
      label="All sales"
      pageSize={25}
      empty="No sales recorded yet."
      columns={[
        {
          id: "receipt",
          header: "Receipt",
          className: "min-w-32 [overflow-wrap:anywhere]",
          sortValue: (sale) => sale.receipt_no,
          cell: (sale) => (
            <>
              <span className="font-mono">{sale.receipt_no}</span>
              <span className="block text-xs text-muted-foreground md:hidden">
                {new Date(sale.device_created_at).toLocaleString()}
              </span>
              <ReversedBadge reversals={sale.reversals} />
            </>
          ),
        },
        {
          id: "when",
          header: "When",
          hideBelow: "md",
          sortValue: (sale) => sale.device_created_at,
          cell: (sale) => new Date(sale.device_created_at).toLocaleString(),
        },
        { id: "till", header: "Till", hideBelow: "lg", sortValue: till, cell: till },
        { id: "paid", header: "Paid by", hideBelow: "lg", cell: (sale) => methodsLabel(sale.tenders) },
        {
          id: "total",
          header: "Total",
          numeric: true,
          sortValue: (sale) => Number(sale.total),
          cell: (sale) => <span className="font-medium">{formatMoney(sale.total, sale.currency)}</span>,
        },
      ]}
      rows={state.sales}
      rowKey={(sale) => sale.id}
      detailsLabel={(sale) => `Items and payments of ${sale.receipt_no}`}
      details={(sale) => (
        <div className="grid gap-2 text-sm">
          <ul className="grid max-w-md gap-1 text-muted-foreground">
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
          <ul className="grid max-w-md gap-1 border-t pt-2 text-muted-foreground" aria-label="Payments">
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
            <ul className="grid max-w-md gap-1 border-t pt-2" aria-label="Voids and returns">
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
        </div>
      )}
      actions={
        canReverse || canHistory
          ? (sale) =>
              [
                canReverse && {
                  label: "Void or return", name: `Void or return ${sale.receipt_no}`, icon: Undo2, primary: true,
                  onClick: () => onOpen({ sale, fromServer: true }),
                },
                canHistory && {
                  label: "History", name: `History of sale ${sale.receipt_no}`, icon: History,
                  href: trailHref({ targetType: "sale", targetId: sale.id, label: `Sale ${sale.receipt_no}` }),
                },
              ].filter(Boolean)
          : undefined
      }
    />
  );
}
