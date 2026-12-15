"use client";

import Big from "big.js";
import { useCallback, useEffect, useMemo, useState } from "react";

import { Button } from "@/components/ui/button";
import { formatMoney } from "@/domain/money";
import { isRecordedTender, PAYMENT_LABELS } from "@/domain/sale";
import { saleDocument } from "@/features/hardware/receipt-document";
import { useSync } from "@/features/sync/sync-provider";

import { discountLabel } from "./cart";
import { copyLine } from "./receipt-paper";
import { ReceiptLogo, useReceiptContext } from "./receipt-logo";
import { useReceiptOutput } from "./receipt-output";
import { PaperReceipt, useReceiptPrinter } from "./receipt-printer";
import { shareReceiptPdf } from "./receipt-share";
import { confirmedLine, hasAmount, receiptDate, receiptHeader, saleTenders } from "./receipt-text";

const SYNC_TEXT = {
  pending: "Saved on this device. It will be sent to the server automatically.",
  synced: "Sent to the server.",
  needs_attention: "The server could not accept this sale. See Needs attention.",
};

export { saleTenders };

const SHARE_NOTE = {
  shared: "",
  cancelled: "",
  saved: "Receipt saved as a PDF. Attach it in WhatsApp or a message.",
  copied: "Receipt copied. Paste it into WhatsApp or a message.",
};

/** On-screen receipt for a sale recorded on this device. Follows its sync status. */
export function Receipt({ sale: initial, onNewSale, primaryLabel = "New sale", copy = false }) {
  const { repo, status, till, drawerOpened } = useSync();
  const [sale, setSale] = useState(initial);
  const [shareNote, setShareNote] = useState("");
  const context = useReceiptContext();
  const printer = useReceiptPrinter(context.receipt_paper);
  const customerOwes = initial.customer_owes ?? null;
  const build = useCallback(
    (job) => saleDocument(sale, context, { copy: job.copy, at: job.at, customerOwes, drawer: job.drawer }),
    [sale, context, customerOwes],
  );
  const recordDrawer = useCallback(
    () => drawerOpened({ reason: "cash_sale", saleId: initial.id }),
    [drawerOpened, initial.id],
  );
  // A sale printed before, here or (in the sale history) anywhere, prints as a copy.
  const output = useReceiptOutput({ printer, copy, build, drawerSale: initial, onDrawerOpened: recordDrawer });
  const printOnPaper = () => output.printOnPaper();

  useEffect(() => {
    let cancelled = false;
    repo.get("sales", initial.id).then((fresh) => !cancelled && fresh && setSale(fresh));
    return () => {
      cancelled = true;
    };
  }, [repo, initial.id, status]);

  async function share() {
    setShareNote("");
    try {
      const outcome = await shareReceiptPdf(sale, context, { customerOwes: initial.customer_owes ?? null });
      setShareNote(SHARE_NOTE[outcome]);
    } catch (error) {
      setShareNote(error.message);
    }
  }

  return (
    <section className="grid gap-4" aria-labelledby="receipt-title">
      <div className="mx-auto w-full max-w-sm rounded-2xl border bg-card p-5 font-mono text-sm shadow-lift">
        <SaleReceiptBody sale={sale} context={context} customerOwes={initial.customer_owes ?? null} titleId="receipt-title" screen />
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
        <Button variant="outline" onClick={printOnPaper}>
          {output.printed ? "Print a copy" : "Print"}
        </Button>
      </div>
      <PaperProblems output={output} />
      {shareNote && (
        <p role="status" className="no-print text-center text-sm text-muted-foreground">{shareNote}</p>
      )}
      <PaperReceipt printer={printer}>
        {(job) => (
          <>
            {job?.copy && <p className="receipt-copy">{copyLine(job.at, (at) => receiptDate(at, context.timezone || undefined))}</p>}
            <SaleReceiptBody sale={sale} context={context} customerOwes={initial.customer_owes ?? null} />
          </>
        )}
      </PaperReceipt>
    </section>
  );
}

/** "Receipt not printed" with a way to try again, and a drawer that didn't open (step 7.5). */
export function PaperProblems({ output }) {
  if (!output.problem && !output.drawerProblem) return null;
  return (
    <div role="alert" className="no-print mx-auto grid max-w-sm gap-2 rounded-xl border border-highlight/45 bg-highlight/10 p-3 text-sm">
      {output.problem && (
        <>
          <p data-testid="receipt-not-printed">Receipt not printed: {output.problem}</p>
          <p className="text-muted-foreground">The sale is saved. Check the printer, then print again.</p>
          <div>
            <Button type="button" size="sm" variant="outline" onClick={() => output.printOnPaper()}>
              Print again
            </Button>
          </div>
        </>
      )}
      {output.drawerProblem && <p data-testid="drawer-problem">{output.drawerProblem}</p>}
    </div>
  );
}

/**
 * The receipt itself, the same on screen and on paper (step 7.3): business details, lines,
 * totals, payments with the "Confirmed by" line and the star for recorded payments, footer.
 */
export function SaleReceiptBody({ sale, context, customerOwes = null, titleId, screen = false }) {
  const currency = sale.currency;
  const tenders = saleTenders(sale);
  const recorded = tenders.some(isRecordedTender);
  const [businessName, ...details] = receiptHeader(context);
  return (
    <>
      <ReceiptLogo logo={context.receipt_logo} />
      <h2 id={titleId} className="text-center text-base font-semibold">{businessName}</h2>
      {details.map((line) => (
        <p key={line} className="text-center text-xs" data-testid={screen ? "receipt-detail" : undefined}>{line}</p>
      ))}
      <p className="text-center text-muted-foreground">
        {context.branch_code} · {context.register_code}
      </p>
      <p className="mt-2 flex justify-between">
        <span>Receipt</span>
        <span>{sale.receipt_no}</span>
      </p>
      <p className="flex justify-between">
        <span>Date</span>
        <span>{receiptDate(sale.created_at, context.timezone || undefined)}</span>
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
            {hasAmount(line.line_discount) && (
              <div className="flex justify-between text-muted-foreground">
                <span>Discount {discountLabel(line.discount, currency)}</span>
                <span>−{formatMoney(line.line_discount, currency)}</span>
              </div>
            )}
          </li>
        ))}
      </ul>
      <hr className="my-2" />
      {hasAmount(sale.discount_total) && (
        <>
          <p className="flex justify-between">
            <span>Subtotal</span>
            <span>{formatMoney(sale.subtotal, currency)}</span>
          </p>
          {sale.sale_discount && (
            <p className="flex justify-between">
              <span>Sale discount {discountLabel(sale.sale_discount, currency)}</span>
              <span>−{formatMoney(sale.sale_discount.amount, currency)}</span>
            </p>
          )}
          <p className="flex justify-between" data-testid={screen ? "receipt-saved" : undefined}>
            <span>You saved</span>
            <span>{formatMoney(sale.discount_total, currency)}</span>
          </p>
        </>
      )}
      <p className="flex justify-between font-semibold">
        <span>Total</span>
        <span>{formatMoney(sale.total, currency)}</span>
      </p>
      {tenders.map((tender) => (
        <div key={tender.id} data-testid={screen ? "receipt-tender" : undefined}>
          <p className="flex justify-between">
            <span>
              {PAYMENT_LABELS[tender.method] ?? tender.method}
              {isRecordedTender(tender) && "*"}
            </span>
            <span>{formatMoney(tender.amount, currency)}</span>
          </p>
          {tender.payment_attempt_id ? (
            <p className="text-xs text-muted-foreground" data-testid={screen ? "receipt-confirmed" : undefined}>
              {confirmedLine(sale, tender)}
            </p>
          ) : (
            tender.reference && <p className="text-xs text-muted-foreground">Ref {tender.reference}</p>
          )}
        </div>
      ))}
      <p className="flex justify-between text-base font-semibold">
        <span>Change</span>
        <span data-testid={screen ? "receipt-change" : undefined}>{formatMoney(sale.change, currency)}</span>
      </p>
      {sale.customer_name && (
        <>
          <hr className="my-2" />
          <p className="flex justify-between">
            <span>Customer</span>
            <span data-testid={screen ? "receipt-customer" : undefined}>{sale.customer_name}</span>
          </p>
          {customerOwes != null && (
            <p className="flex justify-between font-semibold">
              <span>{new Big(customerOwes).lt(0) ? "In credit" : "Now owes"}</span>
              <span data-testid={screen ? "receipt-owes" : undefined}>
                {formatMoney(new Big(customerOwes).abs().toFixed(), currency)}
              </span>
            </p>
          )}
        </>
      )}
      {recorded && (
        <p className="mt-2 text-xs text-muted-foreground" data-testid={screen ? "receipt-recorded-note" : undefined}>
          * Recorded by the cashier, not verified by this app.
        </p>
      )}
      {context.receipt_footer && (
        <p className="mt-3 text-center" data-testid={screen ? "receipt-footer" : undefined}>{context.receipt_footer}</p>
      )}
    </>
  );
}
