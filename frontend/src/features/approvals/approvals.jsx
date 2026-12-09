"use client";

import Link from "next/link";
import { useCallback, useEffect, useState } from "react";

import { FormError } from "@/components/form-field";
import { Button } from "@/components/ui/button";
import { Card, CardContent, CardDescription, CardHeader, CardTitle } from "@/components/ui/card";
import { Input } from "@/components/ui/input";
import { Label } from "@/components/ui/label";
import { formatMoney } from "@/domain/money";
import { useSync } from "@/features/sync/sync-provider";
import { errorMessage } from "@/lib/errors";
import { approvalsApi } from "@/services/api/approvals";

import { approvalErrorText } from "./approval-flow";
import { OfflineKeys } from "./offline-keys-card";

const when = (iso) => (iso ? new Date(iso).toLocaleString() : "—");
const STATUS_LABELS = {
  pending: "Waiting",
  approved: "Approved",
  declined: "Declined",
  used: "Approved and used",
  cancelled: "Cancelled",
  expired: "Expired",
};
const CHANNEL_LABELS = {
  same_till_pin: "PIN on the till",
  remote: "from their device",
  offline_signed: "PIN on the till, without internet",
};

/** Approvals (step 4.2): requests waiting for me, what was decided, and when approval is needed. */
export function Approvals() {
  const { till, online } = useSync();
  const permissions = till.context?.permissions ?? [];
  const approves = permissions.includes("approvals.request.approve");
  const views = permissions.includes("approvals.request.view");
  const manages = permissions.includes("approvals.policy.manage");
  const [version, setVersion] = useState(0);
  const reload = useCallback(() => setVersion((v) => v + 1), []);

  if (!till.context) return <p className="text-sm text-muted-foreground">Loading…</p>;
  return (
    <section className="grid gap-4">
      <h1 className="text-2xl font-semibold sm:text-[1.75rem]">Approvals</h1>
      {!online ? (
        <p className="text-sm text-muted-foreground">Approvals need a connection.</p>
      ) : (
        <>
          {approves && <Waiting version={version} onDecided={reload} />}
          {views && <History version={version} />}
          {views && (
            <p className="text-sm">
              <Link href="/approval-rules/" className="underline underline-offset-4">
                Approval rules
              </Link>
              : when refunds, voids, discounts and stocktakes need approval, and who approves.
            </p>
          )}
          {(approves || manages) && <OfflineKeys manages={manages} />}
        </>
      )}
    </section>
  );
}

function Waiting({ version, onDecided }) {
  const [state, setState] = useState({ loading: true });
  useEffect(() => {
    let cancelled = false;
    const load = () =>
      approvalsApi.list({ status: "pending" }).then(
        (page) => !cancelled && setState({ items: page.results }),
        (error) => !cancelled && setState({ error: errorMessage(error) }),
      );
    load();
    const timer = setInterval(load, 10_000); // a till may be waiting on this screen
    return () => {
      cancelled = true;
      clearInterval(timer);
    };
  }, [version]);

  return (
    <div className="grid gap-2" aria-labelledby="waiting-heading">
      <h2 id="waiting-heading" className="font-semibold">Waiting for you</h2>
      {state.loading && <p className="text-sm text-muted-foreground">Loading…</p>}
      <FormError>{state.error}</FormError>
      {state.items?.length === 0 && <p className="text-sm text-muted-foreground">Nothing is waiting.</p>}
      <ul className="grid gap-2 text-sm" aria-label="Waiting for approval">
        {state.items?.map((r) => <WaitingItem key={r.id} request={r} onDecided={onDecided} />)}
      </ul>
    </div>
  );
}

function WaitingItem({ request, onDecided }) {
  const [reason, setReason] = useState("");
  const [busy, setBusy] = useState(false);
  const [error, setError] = useState("");

  async function decide(decision) {
    setBusy(true);
    setError("");
    try {
      await approvalsApi.decide(request.id, decision, reason);
      onDecided();
    } catch (err) {
      setError(approvalErrorText(err));
      setBusy(false);
    }
  }

  return (
    <li className="grid gap-2 rounded-xl border bg-card shadow-card p-3">
      <div className="flex flex-wrap justify-between gap-2">
        <span className="font-medium">{request.action_label}: {request.summary}</span>
        {request.amount != null && <span className="font-medium">{formatMoney(request.amount, request.currency)}</span>}
      </div>
      <span className="text-muted-foreground">
        Asked by {request.requested_by_name} at {request.register_name ?? request.branch_name ?? "—"}, {when(request.created_at)}
        {request.reason && `, "${request.reason}"`}
      </span>
      <div className="flex flex-wrap items-end gap-2">
        <div className="grid flex-1 gap-1">
          <Label htmlFor={`reason-${request.id}`}>Note (optional)</Label>
          <Input id={`reason-${request.id}`} value={reason} maxLength={200} onChange={(e) => setReason(e.target.value)} />
        </div>
        <Button type="button" disabled={busy} onClick={() => decide("approved")}>Approve</Button>
        <Button type="button" variant="outline" disabled={busy} onClick={() => decide("declined")}>Decline</Button>
      </div>
      <FormError>{error}</FormError>
    </li>
  );
}

function History({ version }) {
  const [state, setState] = useState({ loading: true });
  useEffect(() => {
    let cancelled = false;
    approvalsApi.list({ pageSize: 30 }).then(
      (page) => !cancelled && setState({ items: page.results.filter((r) => r.status !== "pending") }),
      (error) => !cancelled && setState({ error: errorMessage(error) }),
    );
    return () => {
      cancelled = true;
    };
  }, [version]);

  return (
    <div className="grid gap-2">
      <h2 className="font-semibold">Recent</h2>
      <FormError>{state.error}</FormError>
      {state.items?.length === 0 && <p className="text-sm text-muted-foreground">No decisions yet.</p>}
      <ul className="grid gap-1 text-sm" aria-label="Recent approvals">
        {state.items?.map((r) => {
          const decision = r.decisions?.[0];
          return (
            <li key={r.id} className="grid gap-0.5 border-b pb-1">
              <span>
                <span className="font-medium">{STATUS_LABELS[r.status] ?? r.status}</span>, {r.action_label}: {r.summary}
                {r.amount != null && `, ${formatMoney(r.amount, r.currency)}`}
              </span>
              <span className="text-muted-foreground">
                Asked by {r.requested_by_name} {when(r.created_at)}
                {decision && `, ${decision.decision} by ${decision.approver_name} (${CHANNEL_LABELS[decision.channel] ?? decision.channel})`}
                {decision?.reason && `, "${decision.reason}"`}
              </span>
            </li>
          );
        })}
      </ul>
    </div>
  );
}

/** Settings card: one's own approval PIN (D13). Needs the account password. */
export function ApprovalPinCard() {
  const [status, setStatus] = useState(null);
  const [pin, setPin] = useState("");
  const [password, setPassword] = useState("");
  const [error, setError] = useState("");
  const [done, setDone] = useState("");
  const [busy, setBusy] = useState(false);

  useEffect(() => {
    let cancelled = false;
    approvalsApi.myPin().then((s) => !cancelled && setStatus(s), () => {});
    return () => {
      cancelled = true;
    };
  }, []);

  if (!status?.can_approve) return null;

  async function save(event) {
    event.preventDefault();
    setBusy(true);
    setError("");
    setDone("");
    try {
      setStatus(await approvalsApi.setMyPin(pin, password));
      setPin("");
      setPassword("");
      setDone("Saved. Use this PIN to approve refunds and voids on a cashier's till.");
    } catch (err) {
      setError(errorMessage(err));
    } finally {
      setBusy(false);
    }
  }

  return (
    <Card>
      <CardHeader>
        <CardTitle>Approval PIN</CardTitle>
        <CardDescription>
          Type it on a cashier&apos;s till to approve a refund or void there. {status.has_pin ? "You have a PIN." : "You have not set one yet."}
          {status.locked_until && ` Locked after wrong tries until ${new Date(status.locked_until).toLocaleTimeString()}.`}
        </CardDescription>
      </CardHeader>
      <CardContent>
        <form onSubmit={save} className="grid max-w-xs gap-3">
          <div className="grid gap-1">
            <Label htmlFor="new-pin">{status.has_pin ? "New PIN" : "PIN"} (4 to 6 digits)</Label>
            <Input id="new-pin" type="password" inputMode="numeric" autoComplete="off" maxLength={6}
              value={pin} onChange={(e) => setPin(e.target.value.replace(/\D/g, ""))} />
          </div>
          <div className="grid gap-1">
            <Label htmlFor="pin-password">Your account password</Label>
            <Input id="pin-password" type="password" autoComplete="current-password" value={password}
              onChange={(e) => setPassword(e.target.value)} />
          </div>
          <FormError>{error}</FormError>
          {done && <p role="status" className="text-sm text-success">{done}</p>}
          <div><Button type="submit" disabled={busy || pin.length < 4 || !password}>{busy ? "Saving…" : "Save PIN"}</Button></div>
        </form>
      </CardContent>
    </Card>
  );
}
