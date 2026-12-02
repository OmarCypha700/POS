"use client";

import Big from "big.js";
import { useEffect, useState } from "react";

import { Button } from "@/components/ui/button";
import { formatMoney } from "@/domain/money";
import { isRecordedMethod, PAYMENT_LABELS } from "@/domain/sale";
import { useSync } from "@/features/sync/sync-provider";

import { receiptDate, receiptHeader, receiptText, saleTenders, shareReceipt } from "./receipt-text";

const SYNC_TEXT = {
  pending: "Saved on this device. It will be sent to the server automatically.",
  synced: "Sent to the server.",
  needs_attention: "The server could not accept this sale. See Needs attention.",
};

export { saleTenders };

const SHARE_NOTE = { shared: "", copied: "Receipt copied. Paste it into WhatsApp or a message.", cancelled: "" };

/** On-screen receipt for a sale recorded on this device. Follows its sync status. */
export function Receipt({ sale: initial, onNewSale, primaryLabel = "New sale" }) {
  const { repo, status, till } = useSync();
  const [sale, setSale] = useState(initial);
  const [shareNote, setShareNote] = useState("");
  const currency = sale.currency;
  const tenders = saleTenders(sale);
  const recorded = tenders.some((t) => isRecordedMethod(t.method));
  const [businessName, ...details] = receiptHeader(till.context ?? {});

  useEffect(() => {
    let cancelled = false;
    repo.get("sales", initial.id).then((fresh) => !cancelled && fresh && setSale(fresh));
    return () => {
      cancelled = true;
    };
  }, [repo, initial.id, status]);

  async function share() {
    setShareNote("");
    const text = receiptText(sale, till.context ?? {}, { customerOwes: initial.customer_owes ?? null });
    try {
      const outcome = await shareReceipt(text, { title: `Receipt ${sale.receipt_no}` });
      setShareNote(SHARE_NOTE[outcome]);
    } catch (error) {
      setShareNote(error.message);
    }
  }

  return (
    <section className="grid gap-4" aria-labelledby="receipt-title">
      <div className="mx-auto w-full max-w-sm rounded-md border bg-card p-4 font-mono text-sm">
        <h2 id="receipt-title" className="text-center text-base font-semibold">{businessName}</h2>
        {details.map((line) => (
          <p key={line} className="text-center text-xs" data-testid="receipt-detail">{line}</p>
        ))}
        <p className="text-center text-muted-foreground">
          {till.context?.branch_code} · {till.context?.register_code}
        </p>
        <p className="mt-2 flex justify-between">
          <span>Receipt</span>
          <span>{sale.receipt_no}</span>
        </p>
        <p className="flex justify-between">
          <span>Date</span>
          <span>{receiptDate(sale.created_at, till.context?.timezone || undefined)}</span>
        </p>
        <hr className="my-2" />
        <ul className="grid gap-1">
          {sale.lines.map((line) => (
            <li key={line.id}>
              <div>{line.name}</div>
              <div className="flex justify-between text-muted-foreground">
                <span>
                  {line.quantity} × {formatMoney(line.unit_price, currency)}
                </span>
                <span className="text-foreground">{formatMoney(line.line_total, currency)}</span>
              </div>
            </li>
          ))}
        </ul>
        <hr className="my-2" />
        <p className="flex justify-between font-semibold">
          <span>Total</span>
          <span>{formatMoney(sale.total, currency)}</span>
        </p>
        {tenders.map((tender) => (
          <div key={tender.id} data-testid="receipt-tender">
            <p className="flex justify-between">
              <span>
                {PAYMENT_LABELS[tender.method] ?? tender.method}
                {isRecordedMethod(tender.method) && "*"}
              </span>
              <span>{formatMoney(tender.amount, currency)}</span>
            </p>
            {tender.reference && (
              <p className="text-xs text-muted-foreground">Ref {tender.reference}</p>
            )}
          </div>
        ))}
        <p className="flex justify-between text-base font-semibold">
          <span>Change</span>
          <span data-testid="receipt-change">{formatMoney(sale.change, currency)}</span>
        </p>
        {sale.customer_name && (
          <>
            <hr className="my-2" />
            <p className="flex justify-between">
              <span>Customer</span>
              <span data-testid="receipt-customer">{sale.customer_name}</span>
            </p>
            {initial.customer_owes != null && (
              <p className="flex justify-between font-semibold">
                <span>{new Big(initial.customer_owes).lt(0) ? "In credit" : "Now owes"}</span>
                <span data-testid="receipt-owes">
                  {formatMoney(new Big(initial.customer_owes).abs().toFixed(), currency)}
                </span>
              </p>
            )}
          </>
        )}
        {recorded && (
          <p className="mt-2 text-xs text-muted-foreground" data-testid="receipt-recorded-note">
            * Recorded by the cashier, not verified by this app.
          </p>
        )}
        {till.context?.receipt_footer && (
          <p className="mt-3 text-center" data-testid="receipt-footer">{till.context.receipt_footer}</p>
        )}
        <p className="no-print mt-3 text-xs text-muted-foreground" data-testid="receipt-sync">
          {SYNC_TEXT[sale.sync_status] ?? ""}
        </p>
      </div>
      <div className="no-print flex justify-center gap-2">
        <Button onClick={onNewSale} autoFocus>
          {primaryLabel}
        </Button>
        <Button variant="outline" onClick={share}>
          Share
        </Button>
        <Button variant="outline" onClick={() => window.print()}>
          Print
        </Button>
      </div>
      {shareNote && (
        <p role="status" className="no-print text-center text-sm text-muted-foreground">{shareNote}</p>
      )}
    </section>
  );
}
