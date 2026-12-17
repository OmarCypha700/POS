"use client";

import { TableScreenSkeleton } from "@/components/skeleton-screens";
import { SkeletonTable } from "@/components/skeleton";
import Link from "next/link";
import { useCallback, useEffect, useState } from "react";

import { DataTable } from "@/components/data-table";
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
const place = (r) => r.register_name ?? r.branch_name ?? "—";
const pill = "inline-block whitespace-nowrap rounded-full bg-muted px-2 py-0.5 text-xs font-medium";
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

  if (!till.context) return <TableScreenSkeleton rows={4} />;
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
      {state.loading && <SkeletonTable rows={3} columns={4} />}
      <FormError>{state.error}</FormError>
      {state.items && (
        <DataTable
          label="Waiting for approval"
          empty="Nothing is waiting."
          columns={[
            {
              id: "request",
              header: "Request",
              className: "w-full min-w-40 [overflow-wrap:anywhere]",
              cell: (r) => (
                <>
                  <span className="font-medium">
                    {r.action_label}: {r.summary}
                  </span>
                  {r.reason && <span className="block">&quot;{r.reason}&quot;</span>}
                  <span className="block text-xs text-muted-foreground md:hidden">
                    {r.requested_by_name} at {place(r)}, {when(r.created_at)}
                  </span>
                </>
              ),
            },
            {
              id: "who",
              header: "Asked by",
              hideBelow: "md",
              sortValue: (r) => r.requested_by_name,
              cell: (r) => (
                <>
                  {r.requested_by_name}
                  <span className="block text-xs text-muted-foreground">{place(r)}</span>
                </>
              ),
            },
            {
              id: "when",
              header: "When",
              hideBelow: "lg",
              sortValue: (r) => r.created_at,
              cell: (r) => when(r.created_at),
            },
            {
              id: "amount",
              header: "Amount",
              numeric: true,
              sortValue: (r) => Number(r.amount ?? 0),
              cell: (r) =>
                r.amount != null && <span className="font-medium">{formatMoney(r.amount, r.currency)}</span>,
            },
          ]}
          rows={state.items}
          rowKey={(r) => r.id}
          panel={(r) => <Decide request={r} onDecided={onDecided} />}
        />
      )}
    </div>
  );
}

function Decide({ request, onDecided }) {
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
    <div className="grid gap-2">
      <div className="flex flex-wrap items-end gap-2">
        <div className="grid min-w-40 flex-1 gap-1">
          <Label htmlFor={`reason-${request.id}`}>Note (optional)</Label>
          <Input id={`reason-${request.id}`} value={reason} maxLength={200} onChange={(e) => setReason(e.target.value)} />
        </div>
        <div className="flex gap-2">
          <Button type="button" disabled={busy} onClick={() => decide("approved")}>Approve</Button>
          <Button type="button" variant="outline" disabled={busy} onClick={() => decide("declined")}>Decline</Button>
        </div>
      </div>
      <FormError>{error}</FormError>
    </div>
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
      {state.items && (
        <DataTable
          label="Recent approvals"
          pageSize={10}
          empty="No decisions yet."
          columns={[
            {
              id: "request",
              header: "Request",
              className: "w-full min-w-40 [overflow-wrap:anywhere]",
              cell: (r) => (
                <>
                  {r.action_label}: {r.summary}
                  <span className="block text-xs text-muted-foreground md:hidden">
                    Asked by {r.requested_by_name} {when(r.created_at)}
                  </span>
                  <span className="mt-1 block sm:hidden">
                    <span className={pill}>{STATUS_LABELS[r.status] ?? r.status}</span>
                  </span>
                </>
              ),
            },
            {
              id: "status",
              header: "Outcome",
              hideBelow: "sm",
              sortValue: (r) => STATUS_LABELS[r.status] ?? r.status,
              cell: (r) => <span className={pill}>{STATUS_LABELS[r.status] ?? r.status}</span>,
            },
            {
              id: "who",
              header: "Asked by",
              hideBelow: "md",
              sortValue: (r) => r.requested_by_name,
              cell: (r) => r.requested_by_name,
            },
            {
              id: "when",
              header: "When",
              hideBelow: "lg",
              sortValue: (r) => r.created_at,
              cell: (r) => when(r.created_at),
            },
            {
              id: "amount",
              header: "Amount",
              numeric: true,
              sortValue: (r) => Number(r.amount ?? 0),
              cell: (r) => (r.amount != null ? formatMoney(r.amount, r.currency) : ""),
            },
          ]}
          rows={state.items}
          rowKey={(r) => r.id}
          detailsLabel={(r) => `Who decided: ${r.action_label}, ${r.summary}`}
          details={(r) => {
            const decision = r.decisions?.[0];
            return (
              <p className="text-sm text-muted-foreground">
                Asked by {r.requested_by_name} {when(r.created_at)}
                {r.reason && `, "${r.reason}"`}
                {decision && `, ${decision.decision} by ${decision.approver_name} (${CHANNEL_LABELS[decision.channel] ?? decision.channel})`}
                {decision?.reason && `, "${decision.reason}"`}
              </p>
            );
          }}
        />
      )}
    </div>
  );
}

/** Profile card: one's own approval PIN (D13). Needs the account password. */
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
