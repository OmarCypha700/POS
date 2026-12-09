"use client";

import { useEffect, useRef, useState } from "react";

import { FormError } from "@/components/form-field";
import { Button } from "@/components/ui/button";
import { Input } from "@/components/ui/input";
import { Label } from "@/components/ui/label";
import { useSync } from "@/features/sync/sync-provider";
import {
  approveOffline, enrolOfflineKey, offlineApprovers, OfflineApprovalError,
} from "@/offline/approvals/offline-keys";
import { approvalsApi } from "@/services/api/approvals";

import { approvalErrorText, PIN_PATTERN, sortApprovers, waitForDecision } from "./approval-flow";

const RENEW_BEFORE_MS = 2 * 86_400_000; // set a key up again when it has under 2 days left

/**
 * After a manager approves with their PIN on this till (online), quietly set up their key so
 * they can also approve here without internet (step 4.5). Errors are ignored: online approval
 * already worked, and the till simply asks for a connection next time.
 */
async function setUpOfflineKey(repo, approverId, pin) {
  try {
    const [existing] = await repo.query("approval_keys", { index: "membership_id", equals: approverId });
    if (existing && new Date(existing.expires_at).getTime() - Date.now() > RENEW_BEFORE_MS) return;
    await enrolOfflineKey({ repo, api: approvalsApi, approverId, pin });
  } catch {
    // No Ed25519 in this browser, offline approval switched off, or no connection.
  }
}

/**
 * "Manager approval needed" at the till (steps 4.2 and 4.5, D13).
 *
 * Online, it asks the server first: if no approval is needed (a supervisor at the till, an
 * amount within the threshold) it calls onApproved(null) at once. Otherwise a manager types
 * their PIN here, or approves from their own phone while this waits.
 *
 * Without internet, a manager whose key is on this till types their PIN and the till signs
 * the approval (ADR-038); the server checks the signature when the record is sent. `sign`
 * says exactly what is signed, including the id of the record about to be made.
 *
 * onApproved(approval) gets what goes in the record's `approvals`: `{ request_id, action }`
 * online, or `{ action, offline: {...} }` signed here.
 *
 * @param {{ ask: { action: string, summary: string, amount?: string, target_type?: string,
 *   target_id?: string, before?: object, after?: object, reason?: string },
 *   sign: { record_id: string, target_type: string, target_id: string, amount: string,
 *     currency: string, percent?: string|null, requested_by: string },
 *   onApproved: (approval: object|null) => void, onClose: () => void }} props
 */
export function ApprovalPrompt({ ask, sign, onApproved, onClose }) {
  const { repo, online } = useSync();
  // asking | choose | waiting | offline | failed
  const [state, setState] = useState({ step: online ? "asking" : "offline" });
  const [approvers, setApprovers] = useState([]);
  const [approverId, setApproverId] = useState("");
  const [pin, setPin] = useState("");
  const [error, setError] = useState("");
  const [busy, setBusy] = useState(false);
  const request = state.request;
  const asked = useRef(false);
  const waiting = useRef(null);

  useEffect(() => {
    if (asked.current) return; // once, even in development double renders
    asked.current = true;
    async function goOffline() {
      const people = await offlineApprovers(repo, {
        action: ask.action,
        percent: sign?.percent ?? null,
        membershipId: sign?.requested_by,
      });
      setApprovers(people.map((key) => ({ membership_id: key.membership_id, name: key.name, key_id: key.id, has_pin: true })));
      setApproverId(people[0]?.membership_id ?? "");
      setState({ step: "offline" });
    }
    (async () => {
      if (!online) {
        await goOffline();
        return;
      }
      try {
        const result = await approvalsApi.ask(ask);
        if (!result.required) {
          onApproved(null);
          return;
        }
        const people = sortApprovers(await approvalsApi.approvers(result.request.id));
        setApprovers(people);
        setApproverId(people.find((p) => p.has_pin)?.membership_id ?? "");
        setState({ step: "choose", request: result.request });
      } catch (err) {
        if (err?.status === 0 && sign) {
          await goOffline(); // the connection dropped: approve here instead
          return;
        }
        setState({ step: "failed" });
        setError(approvalErrorText(err));
      }
    })();
  }, [ask, sign, online, repo, onApproved]);

  useEffect(() => () => waiting.current?.abort(), []);

  async function approveHere(event) {
    event.preventDefault();
    if (!PIN_PATTERN.test(pin)) {
      setError("Enter the 4 to 6 digit PIN.");
      return;
    }
    setBusy(true);
    setError("");
    try {
      if (state.step === "offline") {
        const chosen = approvers.find((a) => a.membership_id === approverId);
        const approval = await approveOffline({ repo, keyId: chosen.key_id, pin, fields: { action: ask.action, ...sign } });
        onApproved(approval);
        return;
      }
      const decided = await approvalsApi.approveWithPin(request.id, { approverId, pin });
      if (sign) setUpOfflineKey(repo, approverId, pin); // not awaited: the sale goes on
      onApproved({ request_id: decided.id, action: ask.action });
    } catch (err) {
      setError(err instanceof OfflineApprovalError ? err.message : approvalErrorText(err));
      setPin("");
    } finally {
      setBusy(false);
    }
  }

  async function waitForRemote() {
    setError("");
    setState({ step: "waiting", request });
    waiting.current = new AbortController();
    try {
      const decided = await waitForDecision(approvalsApi, request.id, { signal: waiting.current.signal });
      if (decided.status === "approved") onApproved({ request_id: decided.id, action: ask.action });
      else {
        setState({ step: "choose", request });
        setError(
          decided.status === "declined"
            ? `Declined${decided.decisions?.[0]?.reason ? `: ${decided.decisions[0].reason}` : "."}`
            : "The request ran out of time. Ask again.",
        );
      }
    } catch (err) {
      if (err?.name !== "AbortError") setError(approvalErrorText(err));
    }
  }

  async function cancel() {
    waiting.current?.abort();
    if (request && (state.step === "choose" || state.step === "waiting")) {
      await approvalsApi.cancel(request.id).catch(() => {});
    }
    onClose();
  }

  const offline = state.step === "offline";
  const withPin = approvers.filter((a) => a.has_pin);
  return (
    <div className="fixed inset-0 z-50 grid place-items-center bg-overlay p-4" role="presentation">
      <div role="dialog" aria-modal="true" aria-labelledby="approval-heading"
        className="grid w-full max-w-sm gap-3 rounded-2xl border bg-popover p-5 text-sm shadow-lift">
        <h2 id="approval-heading" className="text-base font-semibold">Manager approval needed</h2>
        <p>{ask.summary}</p>
        {state.step === "asking" && <p className="text-muted-foreground">Checking…</p>}
        {offline && (
          <p className="text-muted-foreground" data-testid="offline-approval">
            No internet: a manager set up on this till can approve with their PIN. It is checked when the till is back online.
          </p>
        )}
        {(state.step === "choose" || offline) && (
          <form onSubmit={approveHere} className="grid gap-3">
            {withPin.length > 0 ? (
              <>
                <div className="grid gap-1">
                  <Label htmlFor="approver">Manager</Label>
                  <select id="approver" value={approverId} onChange={(e) => setApproverId(e.target.value)}
                    className="h-9 rounded-lg border border-input bg-card shadow-xs px-2">
                    {withPin.map((a) => (
                      <option key={a.membership_id} value={a.membership_id}>{a.name}</option>
                    ))}
                  </select>
                </div>
                <div className="grid gap-1">
                  <Label htmlFor="approver-pin">Their PIN</Label>
                  <Input id="approver-pin" type="password" inputMode="numeric" autoComplete="off"
                    maxLength={6} value={pin} onChange={(e) => setPin(e.target.value.replace(/\D/g, ""))} autoFocus />
                </div>
                <Button type="submit" disabled={busy}>{busy ? "Checking…" : "Approve"}</Button>
              </>
            ) : offline ? (
              <p>
                No manager can approve on this till without internet yet. Once a manager has approved here with their PIN
                while online, they can approve here offline for 7 days.
              </p>
            ) : (
              <p className="text-muted-foreground">
                No manager here has set an approval PIN yet. A manager can approve from their own phone.
              </p>
            )}
            {!offline && approvers.length > 0 && (
              <Button type="button" variant="outline" onClick={waitForRemote}>
                Ask on the manager&apos;s phone
              </Button>
            )}
            {!offline && approvers.length === 0 && (
              <p className="text-muted-foreground">Nobody can approve this at this branch.</p>
            )}
          </form>
        )}
        {state.step === "waiting" && (
          <p role="status">
            Waiting for a manager to approve on their phone (Approvals page)… This closes by itself.
          </p>
        )}
        <FormError>{error}</FormError>
        <Button type="button" variant="ghost" onClick={cancel}>Cancel</Button>
      </div>
    </div>
  );
}
