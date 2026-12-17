"use client";

import { ListScreenSkeleton } from "@/components/skeleton-screens";
import { useEffect, useState } from "react";

import { Button } from "@/components/ui/button";
import { Card, CardContent, CardDescription, CardHeader, CardTitle } from "@/components/ui/card";
import { formatMoney } from "@/domain/money";

import { ManagerFlags } from "./manager-flags";
import { useSync } from "./sync-provider";

/** Plain-language reasons for server rejections (contracts/errors.json). */
const REASONS = {
  unknown_variant: "A product in this sale no longer exists on the server.",
  unknown_register: "This till is not known to the server any more.",
  currency_mismatch: "The sale was made in a different currency from the business's.",
  invalid_event: "The sale was saved in a form the server could not read (an app problem).",
  invalid_amount: "An amount in the sale is not valid.",
  invalid_quantity: "A quantity in the sale is not valid.",
  sale_id_conflict: "The server already has a different sale with the same id.",
  device_seq_reused: "This device numbered two sales the same way (an app problem).",
  validation_error: "The server refused the request (an app problem).",
  unknown_customer: "The customer named here is not known to the server.",
  customer_id_conflict: "The server already has a different customer with the same id.",
  payment_id_conflict: "The server already has a different payment with the same id.",
  expense_id_conflict: "The server already has a different expense with the same id.",
  opening_id_conflict: "The server already has a different cash drawer opening with the same id.",
};

/** Title, detail line and file name for any kind of event the device sends. */
export function describeEvent(entry) {
  const { sale, customer, payment, expense } = entry.event.payload ?? {};
  if (expense) {
    return {
      title: `Expense${expense.note ? `: ${expense.note}` : ""}`,
      amount: formatMoney(expense.amount, expense.currency),
      file: `expense-${expense.id}`,
      fallback: "The server did not accept this expense.",
    };
  }
  if (sale) {
    return {
      title: `Receipt ${sale.receipt_no}`,
      amount: formatMoney(sale.totals.total, sale.currency),
      file: `sale-${sale.receipt_no}`,
      fallback: "The server did not accept this sale.",
    };
  }
  if (payment) {
    return {
      title: `Customer payment ${payment.receipt_no}`,
      amount: formatMoney(payment.amount, payment.currency),
      file: `payment-${payment.receipt_no}`,
      fallback: "The server did not accept this payment.",
    };
  }
  if (customer) {
    return {
      title: `New customer ${customer.name}`,
      amount: null,
      file: `customer-${customer.id}`,
      fallback: "The server did not accept this customer.",
    };
  }
  if (entry.event.type === "drawer.opened") {
    const opening = entry.event.payload?.opening ?? {};
    return {
      title: opening.reason === "no_sale" ? "Cash drawer opened (no sale)" : "Cash drawer opened (cash sale)",
      amount: null,
      file: `drawer-opening-${opening.id ?? entry.event_id}`,
      fallback: "The server did not accept this record of the drawer opening.",
    };
  }
  return { title: entry.event.type, amount: null, file: entry.event_id, fallback: "The server did not accept this." };
}

function download(entry) {
  const blob = new Blob([JSON.stringify(entry, null, 2)], { type: "application/json" });
  const url = URL.createObjectURL(blob);
  const link = document.createElement("a");
  link.href = url;
  link.download = `${describeEvent(entry).file}.json`;
  link.click();
  URL.revokeObjectURL(url);
}

/**
 * Sales the server would not accept. They stay on this device; nothing here deletes them.
 * The server keeps a record of each rejection too, so support can look them up.
 */
export function NeedsAttention() {
  const { engine, status } = useSync();
  const [entries, setEntries] = useState(null);

  useEffect(() => {
    if (!engine) return undefined;
    let cancelled = false;
    engine.needsAttention().then((rows) => !cancelled && setEntries(rows));
    return () => {
      cancelled = true;
    };
  }, [engine, status?.needsAttention]);

  if (entries === null) return <ListScreenSkeleton />;

  return (
    <section className="grid gap-4">
      <div>
        <h1 className="text-2xl font-semibold sm:text-[1.75rem]">Needs attention</h1>
        <p className="text-sm text-muted-foreground">
          Sales, customers, payments and expenses the server could not accept. They are kept on this
          device. Download the details and send them to your manager or support.
        </p>
      </div>
      {entries.length === 0 && (
        <p className="rounded-xl border border-dashed border-input bg-card/60 px-4 py-10 text-center text-sm text-muted-foreground">
          Nothing needs attention.
        </p>
      )}
      {entries.map((entry) => {
        const about = describeEvent(entry);
        const code = entry.result?.error_code ?? entry.last_error;
        return (
          <Card key={entry.event_id}>
            <CardHeader>
              <CardTitle>{about.title}</CardTitle>
              <CardDescription>
                {new Date(entry.created_at).toLocaleString()}
                {about.amount && `, ${about.amount}`}
              </CardDescription>
            </CardHeader>
            <CardContent className="grid gap-3 text-sm">
              <p>{REASONS[code] ?? about.fallback}</p>
              {entry.result?.error_detail && (
                <p className="text-muted-foreground">Server said: {entry.result.error_detail}</p>
              )}
              <div>
                <Button variant="outline" size="sm" onClick={() => download(entry)}>
                  Download details
                </Button>
              </div>
            </CardContent>
          </Card>
        );
      })}
      <ManagerFlags />
    </section>
  );
}
