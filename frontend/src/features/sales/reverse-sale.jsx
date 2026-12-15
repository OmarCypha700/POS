"use client";

import Big from "big.js";
import { useCallback, useEffect, useMemo, useState } from "react";
import { v7 as uuidv7 } from "uuid";

import { FormError } from "@/components/form-field";
import { Button } from "@/components/ui/button";
import { Input } from "@/components/ui/input";
import { Label } from "@/components/ui/label";
import { formatMoney } from "@/domain/money";
import { needsApproval, proposeRefunds } from "@/domain/reversal";
import { isRecordedMethod, PAYMENT_LABELS } from "@/domain/sale";
import { ApprovalPrompt } from "@/features/approvals/approval-prompt";
import { formatQuantity } from "@/features/checkout/cart";
import { copyLine } from "@/features/checkout/receipt-paper";
import { PaperProblems } from "@/features/checkout/receipt";
import { useReceiptOutput } from "@/features/checkout/receipt-output";
import { ReceiptLogo, useReceiptContext } from "@/features/checkout/receipt-logo";
import { PaperReceipt, useReceiptPrinter } from "@/features/checkout/receipt-printer";
import { receiptDate, receiptHeader } from "@/features/checkout/receipt-text";
import { refundDocument } from "@/features/hardware/receipt-document";
import { useSync } from "@/features/sync/sync-provider";
import { getCustomer } from "@/offline/customers/customers";
import {
  leftOf,
  ownMinutesAgo,
  providerPaymentFor,
  refundableOf,
  ReversalError,
  worthOf,
} from "@/offline/sales/reverse-sale";
import { sessionStore } from "@/services/api/session-store";

const REFUND_LABELS = { ...PAYMENT_LABELS, credit: "Off what they owe" };

const SYNC_TEXT = {
  pending: "Saved on this device. It will be sent to the server automatically.",
  synced: "Sent to the server.",
  needs_attention: "The server could not accept this. See Needs attention.",
};

const QUANTITY = /^\d{0,11}(\.\d{0,3})?$/;

/** What the chosen items are worth, or why they cannot come back. */
function priceItems(sale, items) {
  if (!items.length) return { worth: null, problem: "" };
  for (const item of items) {
    const line = sale.lines.find((l) => l.id === item.line_id);
    if (new Big(item.quantity).gt(leftOf(line))) {
      return { worth: null, problem: `Only ${formatQuantity(leftOf(line))} of ${line.name} can come back.` };
    }
  }
  try {
    return { worth: worthOf(sale, items), problem: "" };
  } catch (err) {
    return { worth: null, problem: err.message };
  }
}

/**
 * Void a whole sale or take back some of its items (step 4.4, doc 16 §4.4). Shows what the
 * items are worth, how the money goes back (D6) and whether a manager must approve (D4).
 * Without internet, a manager set up on this till approves with their PIN (step 4.5).
 *
 * @param {{ sale: object, kind: "void"|"return", onDone: (reversal: object) => void,
 *   onCancel: () => void }} props  `sale` comes from returnableSale.
 */
export function ReverseSale({ sale, kind, onDone, onCancel }) {
  const { repo, online, till, reverse } = useSync();
  const context = till.context ?? {};
  const currency = sale.currency;
  const isVoid = kind === "void";
  const [quantities, setQuantities] = useState({});
  const [restock, setRestock] = useState({});
  const [reason, setReason] = useState("");
  const [allCash, setAllCash] = useState(false);
  const [references, setReferences] = useState({});
  // Step 6.4 (D6-8): offered, not forced. Only online, with the business's provider account.
  const [throughProvider, setThroughProvider] = useState({});
  const gateway = context.payment_gateway;
  const [customerOwes, setCustomerOwes] = useState(null);
  const [approvalAsk, setApprovalAsk] = useState(null);
  const [error, setError] = useState("");
  const [busy, setBusy] = useState(false);

  useEffect(() => {
    if (!sale.customer_id) return undefined;
    let cancelled = false;
    getCustomer(repo, sale.customer_id).then((c) => !cancelled && setCustomerOwes(c?.owed ?? null));
    return () => {
      cancelled = true;
    };
  }, [repo, sale.customer_id]);

  const items = isVoid
    ? sale.lines.map((l) => ({ line_id: l.id, quantity: l.quantity, restock: true }))
    : sale.lines
        .filter((l) => quantities[l.id] && new Big(quantities[l.id] || 0).gt(0))
        .map((l) => ({ line_id: l.id, quantity: quantities[l.id], restock: restock[l.id] !== false }));
  const priced = priceItems(sale, items);
  const worth = priced.worth;
  const refunds = worth
    ? proposeRefunds({ amount: worth.refund_total, remaining: refundableOf(sale), currency, customerOwes, allCash })
    : [];
  const action = isVoid ? "sales.void" : "sales.refund";
  const membershipId = sessionStore.getSession()?.membership_id;
  const approvalNeeded =
    worth !== null &&
    needsApproval({
      rules: context.approval_rules,
      permissions: context.permissions ?? [],
      action,
      amount: worth.refund_total,
      ownMinutesAgo: isVoid ? ownMinutesAgo(sale, membershipId) : null,
    });
  const canSwitchToCash = allCash || refunds.some((r) => isRecordedMethod(r.method));
  const sendable = (r) => Boolean(online && gateway && providerPaymentFor(sale, r.method));
  const viaProvider = (r) => sendable(r) && throughProvider[r.method];

  async function commit(approvals, id) {
    setBusy(true);
    setError("");
    try {
      const reversal = await reverse({
        ...(id ? { id } : {}),
        sale,
        kind,
        items,
        refunds: refunds.map((r) => {
          const paid = sendable(r) && throughProvider[r.method] ? providerPaymentFor(sale, r.method) : null;
          return paid
            ? { ...r, payment_attempt_id: paid.payment_attempt_id }
            : { ...r, reference: references[r.method] ?? "" };
        }),
        reason,
        approvals,
      });
      onDone(reversal);
    } catch (err) {
      setError(err instanceof ReversalError ? err.message : err.message || "Could not save. Please try again.");
      setBusy(false);
    }
  }

  function submit(event) {
    event.preventDefault();
    setError("");
    if (!worth) {
      setError(priced.problem || "Choose what comes back.");
      return;
    }
    if (!reason.trim()) {
      setError("Say why (for example: rang up by mistake, damaged, wrong size).");
      return;
    }
    if (!approvalNeeded) {
      commit([]);
      return;
    }
    const what = isVoid ? `Void receipt ${sale.receipt_no}` : `Return from receipt ${sale.receipt_no}`;
    // Without internet a manager set up on this till signs the approval (step 4.5). The
    // signature names this void or return, so its id is made now.
    const id = uuidv7();
    setApprovalAsk({
      id,
      sign: {
        record_id: id,
        target_type: "sale",
        target_id: sale.id,
        amount: worth.refund_total,
        currency,
        requested_by: membershipId,
      },
      ask: {
        action,
        summary: `${what}: refund ${formatMoney(worth.refund_total, currency)}`,
        amount: worth.refund_total,
        target_type: "sale",
        target_id: sale.id,
        before: { receipt_no: sale.receipt_no, total: sale.total },
        after: {
          refund_total: worth.refund_total,
          items: items.map((i) => ({
            name: sale.lines.find((l) => l.id === i.line_id).name,
            quantity: i.quantity,
            restock: i.restock,
          })),
          refunds: refunds.map((r) => ({ method: r.method, amount: r.amount })),
        },
        reason: reason.trim().slice(0, 200),
      },
    });
  }

  return (
    <section className="grid gap-4" aria-labelledby="reverse-title">
      {approvalAsk && (
        <ApprovalPrompt
          ask={approvalAsk.ask}
          sign={approvalAsk.sign}
          onApproved={(approval) => {
            const { id } = approvalAsk;
            setApprovalAsk(null);
            commit(approval ? [approval] : [], id);
          }}
          onClose={() => setApprovalAsk(null)}
        />
      )}
      <div>
        <h2 id="reverse-title" className="text-xl font-semibold">
          {isVoid ? "Void sale" : "Return items"}, <span className="font-mono">{sale.receipt_no}</span>
        </h2>
        <p className="text-sm text-muted-foreground">
          {receiptDate(sale.created_at, context.timezone || undefined)}, total {formatMoney(sale.total, currency)}
          {sale.customer_name ? `, ${sale.customer_name}` : ""}
        </p>
        <p className="text-sm text-muted-foreground">
          {isVoid
            ? "Everything goes back on the shelf and every payment is refunded. The sale stays on record."
            : "Choose what comes back. The sale stays on record; this return is added to it."}
        </p>
      </div>

      <form className="grid gap-4" onSubmit={submit} noValidate>
        <ul className="divide-y overflow-hidden rounded-xl border bg-card shadow-card" aria-label="Items">
          {sale.lines.map((line) => {
            const left = leftOf(line);
            const none = new Big(left).eq(0);
            return (
              <li key={line.id} className="grid gap-2 px-3 py-2 text-sm sm:grid-cols-[1fr_auto] sm:items-center">
                <div>
                  <p className="font-medium">{line.name}</p>
                  <p className="text-muted-foreground">
                    Sold {formatQuantity(line.quantity)}, {formatMoney(line.net_total, currency)}
                    {new Big(line.returned).gt(0) && `, ${formatQuantity(line.returned)} already back`}
                  </p>
                </div>
                {!isVoid && (
                  <div className="flex flex-wrap items-center gap-3">
                    <Label htmlFor={`qty-${line.id}`} className="sr-only">How many of {line.name} come back</Label>
                    <Input
                      id={`qty-${line.id}`}
                      className="w-20"
                      inputMode="decimal"
                      placeholder="0"
                      disabled={none}
                      value={quantities[line.id] ?? ""}
                      onChange={(e) => {
                        const value = e.target.value.trim();
                        if (QUANTITY.test(value)) setQuantities((q) => ({ ...q, [line.id]: value }));
                      }}
                    />
                    <span className="text-muted-foreground">of {formatQuantity(left)}</span>
                    <label className="flex items-center gap-1">
                      <input
                        type="checkbox"
                        aria-label={`${line.name} goes back on the shelf`}
                        checked={restock[line.id] !== false}
                        disabled={none}
                        onChange={(e) => setRestock((r) => ({ ...r, [line.id]: e.target.checked }))}
                      />
                      Back on the shelf
                    </label>
                  </div>
                )}
              </li>
            );
          })}
        </ul>

        <div className="grid gap-1">
          <Label htmlFor="reverse-reason">Why?</Label>
          <Input
            id="reverse-reason"
            value={reason}
            maxLength={200}
            onChange={(e) => setReason(e.target.value)}
            placeholder={isVoid ? "Rang up by mistake" : "Damaged, wrong size, changed mind…"}
          />
        </div>

        <div className="grid gap-2 rounded-xl border bg-card shadow-card p-3 text-sm" aria-label="Refund">
          <p className="flex justify-between font-semibold">
            <span>Refund</span>
            <span data-testid="refund-total">{worth ? formatMoney(worth.refund_total, currency) : "—"}</span>
          </p>
          {refunds.map((r) => (
            <div key={r.method} className="grid gap-1">
              <p className="flex justify-between text-muted-foreground">
                <span>
                  {REFUND_LABELS[r.method] ?? r.method}
                  {isRecordedMethod(r.method) && !viaProvider(r) && "*"}
                </span>
                <span>{formatMoney(r.amount, currency)}</span>
              </p>
              {sendable(r) && (
                <label className="flex items-center gap-2">
                  <input
                    type="checkbox"
                    checked={Boolean(throughProvider[r.method])}
                    onChange={(e) => setThroughProvider((x) => ({ ...x, [r.method]: e.target.checked }))}
                  />
                  Send it back through {gateway.name}
                </label>
              )}
              {viaProvider(r) && (
                <p className="text-xs text-muted-foreground">
                  {gateway.name} returns it to the customer&apos;s {PAYMENT_LABELS[r.method]}
                  {approvalNeeded ? " once a manager approves it." : "."} Check it on the Payments page.
                </p>
              )}
              {isRecordedMethod(r.method) && !viaProvider(r) && (
                <Input
                  aria-label={`${PAYMENT_LABELS[r.method]} reference`}
                  placeholder="Reference (optional)"
                  value={references[r.method] ?? ""}
                  maxLength={100}
                  onChange={(e) => setReferences((x) => ({ ...x, [r.method]: e.target.value }))}
                />
              )}
            </div>
          ))}
          {canSwitchToCash && (
            <label className="flex items-center gap-2">
              <input type="checkbox" checked={allCash} onChange={(e) => setAllCash(e.target.checked)} />
              Give it back in cash instead
            </label>
          )}
          {refunds.some((r) => isRecordedMethod(r.method) && !viaProvider(r)) && (
            <p className="text-xs text-muted-foreground">
              * Send it from the shop&apos;s phone or card machine. The app records it; it does not send it.
            </p>
          )}
          {refunds.some((r) => r.method === "credit") && (
            <p className="text-xs text-muted-foreground">The amount comes off what {sale.customer_name ?? "the customer"} owes.</p>
          )}
          {approvalNeeded && (
            <p className="text-warning" data-testid="approval-needed">
              A supervisor or manager must approve this
              {online ? "." : ". Without internet, a manager set up on this till approves with their PIN."}
            </p>
          )}
        </div>

        {(error || priced.problem) && <FormError>{error || priced.problem}</FormError>}
        <div className="flex flex-wrap gap-2">
          <Button type="submit" disabled={busy || !worth}>
            {approvalNeeded ? `Ask a manager and ${isVoid ? "void" : "return"}` : isVoid ? "Void" : "Return"}
            {worth ? `, refund ${formatMoney(worth.refund_total, currency)}` : ""}
          </Button>
          <Button type="button" variant="outline" onClick={onCancel} disabled={busy}>
            Cancel
          </Button>
        </div>
      </form>
    </section>
  );
}

/** The refund receipt for a void or return made on this device. Follows its sync status. */
export function RefundReceipt({ reversal: initial, onDone, primaryLabel = "Done", copy = false }) {
  const { repo, status, till } = useSync();
  const [reversal, setReversal] = useState(initial);
  const context = useReceiptContext();
  const printer = useReceiptPrinter(context.receipt_paper);
  const customerOwes = initial.customer_owes ?? null;
  const build = useCallback(
    (job) => refundDocument(reversal, context, { copy: job.copy, at: job.at, customerOwes }),
    [reversal, context, customerOwes],
  );
  // Refunds print by themselves like sales; the drawer is opened with "Open drawer" (recorded).
  const output = useReceiptOutput({ printer, copy, build });

  useEffect(() => {
    let cancelled = false;
    repo.get("reversals", initial.id).then((fresh) => !cancelled && fresh && setReversal(fresh));
    return () => {
      cancelled = true;
    };
  }, [repo, initial.id, status]);

  return (
    <section className="grid gap-4" aria-labelledby="refund-title">
      <div className="mx-auto w-full max-w-sm rounded-2xl border bg-card p-5 font-mono text-sm shadow-lift">
        <RefundReceiptBody reversal={reversal} context={context} customerOwes={initial.customer_owes ?? null} titleId="refund-title" screen />
        <p className="no-print mt-3 text-xs text-muted-foreground" data-testid="refund-sync">
          {SYNC_TEXT[reversal.sync_status] ?? ""}
        </p>
      </div>
      <div className="no-print flex justify-center gap-2">
        <Button onClick={onDone} autoFocus>
          {primaryLabel}
        </Button>
        <Button variant="outline" onClick={() => output.printOnPaper()}>
          {output.printed ? "Print a copy" : "Print"}
        </Button>
      </div>
      <PaperProblems output={output} />
      <PaperReceipt printer={printer}>
        {(job) => (
          <>
            {job?.copy && <p className="receipt-copy">{copyLine(job.at, (at) => receiptDate(at, context.timezone || undefined))}</p>}
            <RefundReceiptBody reversal={reversal} context={context} customerOwes={initial.customer_owes ?? null} />
          </>
        )}
      </PaperReceipt>
    </section>
  );
}

/** A refund receipt's content, the same on screen and on paper (step 7.3). */
function RefundReceiptBody({ reversal, context, customerOwes = null, titleId, screen = false }) {
  const currency = reversal.currency;
  const [businessName, ...details] = receiptHeader(context);
  return (
    <>
      <ReceiptLogo logo={context.receipt_logo} />
      <h2 id={titleId} className="text-center text-base font-semibold">{businessName}</h2>
      {details.map((line) => (
        <p key={line} className="text-center text-xs">{line}</p>
      ))}
      <p className="mt-2 text-center font-semibold" data-testid={screen ? "refund-kind" : undefined}>
        {reversal.kind === "void" ? "VOID" : "RETURN"} · REFUND
      </p>
      <p className="mt-2 flex justify-between">
        <span>Refund no.</span>
        <span>{reversal.receipt_no}</span>
      </p>
      <p className="flex justify-between">
        <span>For receipt</span>
        <span>{reversal.sale_receipt_no}</span>
      </p>
      <p className="flex justify-between">
        <span>Date</span>
        <span>{receiptDate(reversal.created_at, context.timezone || undefined)}</span>
      </p>
      <hr className="my-2" />
      <ul className="grid gap-1">
        {reversal.lines.map((line) => (
          <li key={line.id} className="flex justify-between">
            <span>
              {line.name} × {formatQuantity(line.quantity)}
              {!line.restock && <span className="text-muted-foreground"> (written off)</span>}
            </span>
            <span>{formatMoney(line.amount, currency)}</span>
          </li>
        ))}
      </ul>
      <hr className="my-2" />
      <p className="flex justify-between font-semibold">
        <span>Refunded</span>
        <span data-testid={screen ? "refund-receipt-total" : undefined}>{formatMoney(reversal.refund_total, currency)}</span>
      </p>
      {reversal.refunds.map((r) => (
        <div key={r.id}>
          <p className="flex justify-between">
            <span>
              {REFUND_LABELS[r.method] ?? r.method}
              {isRecordedMethod(r.method) && !r.payment_attempt_id && "*"}
            </span>
            <span>{formatMoney(r.amount, currency)}</span>
          </p>
          {r.payment_attempt_id && (
            <p className="text-xs">Sent back through {reversal.provider_name || "the payment provider"}</p>
          )}
          {r.reference && <p className="text-xs text-muted-foreground">Ref {r.reference}</p>}
        </div>
      ))}
      {reversal.customer_name && customerOwes != null && (
        <p className="mt-2 flex justify-between">
          <span>{reversal.customer_name} {new Big(customerOwes).lt(0) ? "in credit" : "now owes"}</span>
          <span>{formatMoney(new Big(customerOwes).abs().toFixed(), currency)}</span>
        </p>
      )}
      <p className="mt-2 text-xs">Reason: {reversal.reason}</p>
      {reversal.refunds.some((r) => isRecordedMethod(r.method) && !r.payment_attempt_id) && (
        <p className="mt-1 text-xs text-muted-foreground">* Recorded by the cashier, not verified by this app.</p>
      )}
    </>
  );
}

/** Voids and returns of one sale, as a short list under it. */
export function ReversalList({ reversals, currency, onOpen }) {
  if (!reversals.length) return null;
  return (
    <ul className="grid gap-1 text-sm" aria-label="Voids and returns of this sale">
      {reversals.map((r) => (
        <li key={r.id} className="flex flex-wrap items-center justify-between gap-2 rounded-xl border bg-card shadow-card px-3 py-1.5">
          <span>
            {r.kind === "void" ? "Voided" : "Returned"}, <span className="font-mono">{r.receipt_no}</span>
            {r.sync_status === "pending" && <span className="text-muted-foreground">, not sent yet</span>}
            {r.conflicts?.length > 0 && <span className="text-muted-foreground">, flagged for manager</span>}
          </span>
          <span className="flex items-center gap-2">
            −{formatMoney(r.refund_total, currency)}
            {onOpen && (
              <Button size="sm" variant="outline" onClick={() => onOpen(r)}>
                Refund receipt
              </Button>
            )}
          </span>
        </li>
      ))}
    </ul>
  );
}
