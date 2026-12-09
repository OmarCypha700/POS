"use client";

import { useState } from "react";

import { FormError } from "@/components/form-field";
import { Button } from "@/components/ui/button";
import { Input } from "@/components/ui/input";
import { Label } from "@/components/ui/label";
import { ReportBrowser } from "@/features/reports/reports";
import { PAYMENT_REPORTS } from "@/features/reports/report-logic";
import { useSync } from "@/features/sync/sync-provider";
import { errorMessage } from "@/lib/errors";
import { api } from "@/services/api/client";

import {
  ACTION_LABELS,
  allowedActions,
  attachProblem,
  closeProblem,
  fetchSummary,
  receiptLookupUrl,
  refundProblem,
  settlementRange,
} from "./payments-logic";

/**
 * Payments (step 6.5, doc 21 §5.5): what the provider confirmed, what staff only recorded,
 * payments taken but on no sale, payments still waiting, and what the provider paid out.
 * The server builds every table; nothing here changes a sale or a payment except the
 * buttons, which the server checks and audits. Step 6.4 adds refunds through the provider.
 */
export function Payments() {
  const { till } = useSync();
  const permissions = till.context?.permissions ?? [];
  return (
    <ReportBrowser
      title="Payments"
      list={PAYMENT_REPORTS}
      noAccess="You do not have access to payments."
      offlineNote="Payments taken through the provider are checked by the server."
      toolbar={({ from, to, refresh }) => <FetchSettlements from={from} to={to} refresh={refresh} />}
      rowActions={(row, refresh) => <RowActions row={row} refresh={refresh} permissions={permissions} />}
    />
  );
}

function FetchSettlements({ from, to, refresh }) {
  const [state, setState] = useState({ busy: false, message: "", error: "" });
  async function fetchNow() {
    setState({ busy: true, message: "", error: "" });
    try {
      const result = await api.post("/api/v1/payment-settlements/fetch", settlementRange(from, to));
      setState({ busy: false, message: fetchSummary(result), error: "" });
      refresh();
    } catch (err) {
      setState({ busy: false, message: "", error: errorMessage(err) });
    }
  }
  return (
    <div className="grid gap-1">
      <Button type="button" variant="outline" onClick={fetchNow} disabled={state.busy}>
        {state.busy ? "Fetching…" : "Fetch settlements"}
      </Button>
      {state.message && (
        <p role="status" className="max-w-xs text-xs text-muted-foreground">
          {state.message}
        </p>
      )}
      <FormError>{state.error}</FormError>
    </div>
  );
}

function RowActions({ row, refresh, permissions }) {
  // "refund", "close" and "attach" open a small form; the others are one click.
  const [open, setOpen] = useState("");
  const [busy, setBusy] = useState(false);
  const [error, setError] = useState("");
  const actions = allowedActions(row._actions, permissions);

  async function run(action) {
    setBusy(true);
    setError("");
    try {
      if (action === "check") await api.post(`/api/v1/payment-attempts/${row._id}/check`);
      // Reading a refund asks the provider about it when it is still open (step 6.4).
      if (action === "check_refund") await api.get(`/api/v1/payment-refunds/${row._id}`);
      if (action === "approve") await api.post(`/api/v1/payment-refunds/${row._id}/approve`);
      refresh();
    } catch (err) {
      setError(errorMessage(err));
    } finally {
      setBusy(false);
    }
  }

  const done = () => {
    setOpen("");
    refresh();
  };
  return (
    <div className="grid min-w-40 gap-1">
      {!open && (
        <div className="flex flex-wrap gap-1">
          {actions.map((a) =>
            ["attach", "refund", "close"].includes(a) ? (
              <Button key={a} type="button" size="sm" variant="outline" onClick={() => setOpen(a)}>
                {ACTION_LABELS[a]}
              </Button>
            ) : (
              <Button key={a} type="button" size="sm" variant="outline" onClick={() => run(a)} disabled={busy}>
                {busy ? "Working…" : ACTION_LABELS[a]}
              </Button>
            ),
          )}
        </div>
      )}
      {open === "attach" && <AttachForm paymentId={row._id} onDone={done} onCancel={() => setOpen("")} />}
      {open === "refund" && (
        <RefundForm paymentId={row._id} refundable={row._refundable} onDone={done} onCancel={() => setOpen("")} />
      )}
      {open === "close" && <CloseForm refundId={row._id} onDone={done} onCancel={() => setOpen("")} />}
      <FormError>{error}</FormError>
    </div>
  );
}

/** Step 6.4 (doc 21 §5.5): money paid through the provider but on no sale goes back the same
 * way. The manager who asks is the approver; the server checks and audits it. */
function RefundForm({ paymentId, refundable, onDone, onCancel }) {
  const [amount, setAmount] = useState(refundable && refundable !== "0" ? refundable : "");
  const [reason, setReason] = useState("");
  const [busy, setBusy] = useState(false);
  const [error, setError] = useState("");

  async function submit(event) {
    event.preventDefault();
    const problem = refundProblem({ amount, reason }, refundable);
    if (problem) {
      setError(problem);
      return;
    }
    setBusy(true);
    setError("");
    try {
      await api.post(`/api/v1/payment-attempts/${paymentId}/refund`, { amount: amount.trim(), reason: reason.trim() });
      onDone();
    } catch (err) {
      setError(errorMessage(err));
    } finally {
      setBusy(false);
    }
  }

  const amountId = `refund-amount-${paymentId}`;
  const reasonId = `refund-reason-${paymentId}`;
  return (
    <form onSubmit={submit} className="grid gap-2 rounded-xl border bg-card shadow-card p-2" aria-label="Refund through the provider">
      <div className="grid gap-1">
        <Label htmlFor={amountId}>Amount to refund</Label>
        <Input id={amountId} inputMode="decimal" value={amount} onChange={(e) => setAmount(e.target.value)} />
      </div>
      <div className="grid gap-1">
        <Label htmlFor={reasonId}>Why the money goes back</Label>
        <Input id={reasonId} value={reason} maxLength={200} onChange={(e) => setReason(e.target.value)} />
      </div>
      <p className="text-xs text-muted-foreground">
        The provider sends it back to the customer. You approve it by sending it; it is recorded in the audit log.
      </p>
      <FormError>{error}</FormError>
      <div className="flex gap-1">
        <Button type="submit" size="sm" disabled={busy}>
          {busy ? "Sending…" : "Refund"}
        </Button>
        <Button type="button" size="sm" variant="ghost" onClick={onCancel} disabled={busy}>
          Cancel
        </Button>
      </div>
    </form>
  );
}

/** Close a refund the provider will not send: refused, or not approved. Never marks it refunded. */
function CloseForm({ refundId, onDone, onCancel }) {
  const [note, setNote] = useState("");
  const [busy, setBusy] = useState(false);
  const [error, setError] = useState("");

  async function submit(event) {
    event.preventDefault();
    const problem = closeProblem(note);
    if (problem) {
      setError(problem);
      return;
    }
    setBusy(true);
    setError("");
    try {
      await api.post(`/api/v1/payment-refunds/${refundId}/close`, { note: note.trim() });
      onDone();
    } catch (err) {
      setError(errorMessage(err));
    } finally {
      setBusy(false);
    }
  }

  const noteId = `close-note-${refundId}`;
  return (
    <form onSubmit={submit} className="grid gap-2 rounded-xl border bg-card shadow-card p-2" aria-label="Close the refund">
      <div className="grid gap-1">
        <Label htmlFor={noteId}>Note</Label>
        <Input id={noteId} value={note} maxLength={200} onChange={(e) => setNote(e.target.value)} />
      </div>
      <p className="text-xs text-muted-foreground">
        It stays recorded as not refunded through the provider. This is in the audit log.
      </p>
      <FormError>{error}</FormError>
      <div className="flex gap-1">
        <Button type="submit" size="sm" disabled={busy}>
          {busy ? "Closing…" : "Close refund"}
        </Button>
        <Button type="button" size="sm" variant="ghost" onClick={onCancel} disabled={busy}>
          Cancel
        </Button>
      </div>
    </form>
  );
}

function AttachForm({ paymentId, onDone, onCancel }) {
  const [receipt, setReceipt] = useState("");
  const [reason, setReason] = useState("");
  const [busy, setBusy] = useState(false);
  const [error, setError] = useState("");

  async function attach(event) {
    event.preventDefault();
    const problem = attachProblem({ receipt, reason });
    if (problem) {
      setError(problem);
      return;
    }
    setBusy(true);
    setError("");
    try {
      const found = await api.get(receiptLookupUrl(receipt));
      const sale = found.results?.[0];
      if (!sale) {
        setError("No sale has that receipt number.");
        return;
      }
      await api.post(`/api/v1/sales/${sale.id}/attach-payment`, { payment: paymentId, reason: reason.trim() });
      onDone();
    } catch (err) {
      setError(errorMessage(err));
    } finally {
      setBusy(false);
    }
  }

  const receiptId = `attach-receipt-${paymentId}`;
  const reasonId = `attach-reason-${paymentId}`;
  return (
    <form onSubmit={attach} className="grid gap-2 rounded-xl border bg-card shadow-card p-2" aria-label="Attach to a sale">
      <div className="grid gap-1">
        <Label htmlFor={receiptId}>Sale&apos;s receipt number</Label>
        <Input id={receiptId} value={receipt} onChange={(e) => setReceipt(e.target.value)} autoComplete="off" />
      </div>
      <div className="grid gap-1">
        <Label htmlFor={reasonId}>Why it belongs to that sale</Label>
        <Input id={reasonId} value={reason} maxLength={200} onChange={(e) => setReason(e.target.value)} />
      </div>
      <p className="text-xs text-muted-foreground">The sale itself is not changed. This is recorded in the audit log.</p>
      <FormError>{error}</FormError>
      <div className="flex gap-1">
        <Button type="submit" size="sm" disabled={busy}>
          {busy ? "Attaching…" : "Attach"}
        </Button>
        <Button type="button" size="sm" variant="ghost" onClick={onCancel} disabled={busy}>
          Cancel
        </Button>
      </div>
    </form>
  );
}
