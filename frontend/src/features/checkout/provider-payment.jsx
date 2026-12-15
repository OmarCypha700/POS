"use client";

import { useEffect, useRef, useState } from "react";
import { v7 as uuidv7 } from "uuid";

import { FormError } from "@/components/form-field";
import { QrCode } from "@/components/qr-code";
import { Button } from "@/components/ui/button";
import { MoneyInput } from "@/components/money-input";
import { Input } from "@/components/ui/input";
import { Label } from "@/components/ui/label";
import { formatMoney } from "@/domain/money";
import { errorMessage } from "@/lib/errors";
import { api } from "@/services/api/client";

import {
  linkAvailable,
  linkMethodsText,
  NETWORK_LABELS,
  paidPaymentRow,
  paymentState,
  POLL_MS,
  requestBody,
  secondsLeft,
} from "./provider-payment-logic";

const selectClass = "h-10 rounded-lg border bg-card pl-3 text-sm shadow-xs";

/**
 * Request payment (step 6.3, doc 21 §5.3): the customer approves on their own phone. The till
 * shows only what the server says after asking the provider itself. A provider problem never
 * blocks the sale: the cashier can stop waiting and take the payment another way.
 *
 * Two ways to ask: a prompt on the customer's MoMo phone, or a QR code of the provider's
 * checkout page, which the customer scans and pays on their own phone (MoMo or card).
 */
export function ProviderPayment({ gateway, currency, registerId, due, online, onPaid, onClose, onActive, onQr }) {
  const [form, setForm] = useState({
    way: "momo",
    amount: due,
    network: gateway.channels?.momo?.[0] ?? "mtn",
    phone: "",
    email: "",
  });
  const qr = linkAvailable(gateway);
  const [attempt, setAttempt] = useState(null);
  const [asking, setAsking] = useState(false);
  const [error, setError] = useState("");
  const [now, setNow] = useState(() => Date.now());
  const [connection, setConnection] = useState("");
  const timeoutAt = useRef(null);
  const done = useRef(false);
  const timedOut = useRef(false);
  const set = (key) => (e) => setForm((f) => ({ ...f, [key]: e.target.value }));
  const shown = attempt || asking ? paymentState(attempt, { now, timeoutAt: timeoutAt.current }) : { state: "idle" };
  const { state } = shown;
  // Stopped by the timeout: say why, not just "stopped waiting".
  const text =
    timedOut.current && attempt?.status === "cancelled"
      ? paymentState({ status: "pending" }, { now: 1, timeoutAt: 0 }).text
      : shown.text;

  // Ask the server every few seconds; the server asks the provider (at most every 3 seconds).
  useEffect(() => {
    if (!attempt || state !== "waiting") return undefined;
    const timer = setInterval(async () => {
      setNow(Date.now());
      if (!online) {
        setConnection("No internet. The payment is still on the server; its result shows here when the till is back online.");
        return;
      }
      try {
        setAttempt(await api.get(`/api/v1/payment-attempts/${attempt.id}`));
        setConnection("");
      } catch {
        setConnection("Could not reach the server. Still trying…");
      }
    }, POLL_MS);
    return () => clearInterval(timer);
  }, [attempt, state, online]);

  // Paid: becomes a locked payment row for exactly what the provider confirmed.
  useEffect(() => {
    if (state === "paid" && attempt && !done.current) {
      done.current = true;
      onPaid(paidPaymentRow(attempt, currency, `v${attempt.id}`));
      onClose();
    }
  }, [state, attempt, currency, onPaid, onClose]);

  // While a payment is being waited for, the till must not switch to another way of paying:
  // the customer may be approving it right now.
  const active = asking || state === "waiting";
  useEffect(() => {
    onActive?.(active);
    return () => onActive?.(false);
  }, [active, onActive]);

  // The customer screen shows this address as a QR code while the customer is paying (doc 29).
  const qrUrl = attempt?.channel === "link" && attempt.checkout_url && state === "waiting" ? attempt.checkout_url : null;
  useEffect(() => {
    onQr?.(qrUrl);
    return () => onQr?.(null);
  }, [qrUrl, onQr]);

  // Timed out: stop waiting (the server keeps checking, so a late payment shows up as paid,
  // not used). If it was paid in the meantime, use it.
  useEffect(() => {
    if (state !== "timed_out" || !attempt) return;
    timedOut.current = true;
    api.post(`/api/v1/payment-attempts/${attempt.id}/cancel`).then(setAttempt, async () => {
      try {
        setAttempt(await api.get(`/api/v1/payment-attempts/${attempt.id}`));
      } catch {
        /* the server keeps checking it */
      }
    });
  }, [state, attempt]);

  async function ask(event) {
    event.preventDefault();
    const { problem, body } = requestBody(form, { gateway, currency, registerId, id: uuidv7() });
    if (problem) {
      setError(problem);
      return;
    }
    setError("");
    setAsking(true);
    done.current = false;
    try {
      const created = await api.post("/api/v1/payment-attempts", body);
      timeoutAt.current = new Date(created.till_timeout_at).getTime() || Date.now() + gateway.till_timeout_seconds * 1000;
      setNow(Date.now());
      setAttempt(created);
    } catch (err) {
      setError(errorMessage(err));
    } finally {
      setAsking(false);
    }
  }

  async function stopWaiting() {
    try {
      setAttempt(await api.post(`/api/v1/payment-attempts/${attempt.id}/cancel`));
    } catch {
      // Finished meanwhile (paid or failed): show what it became.
      try {
        setAttempt(await api.get(`/api/v1/payment-attempts/${attempt.id}`));
      } catch (err) {
        setError(errorMessage(err));
      }
    }
  }

  function again() {
    timedOut.current = false;
    setAttempt(null);
    setConnection("");
    timeoutAt.current = null;
    setForm((f) => ({ ...f, amount: due }));
  }

  if (attempt) {
    return (
      <div className="grid gap-2 rounded-xl bg-muted/60 p-3" role="status" aria-live="polite" data-testid="provider-payment">
        <p className="text-sm font-medium">
          {attempt.channel === "link"
            ? `${formatMoney(attempt.amount, currency)} by QR code`
            : `${formatMoney(attempt.amount, currency)} from ${attempt.customer_phone} (${NETWORK_LABELS[attempt.network] ?? attempt.network})`}
        </p>
        {attempt.channel === "link" && attempt.checkout_url && state === "waiting" && (
          <div className="grid justify-items-center gap-1">
            <QrCode value={attempt.checkout_url} label={`QR code to pay ${formatMoney(attempt.amount, currency)}`} />
            <p className="text-center text-sm">
              Ask the customer to scan this with their phone camera and pay by {linkMethodsText(gateway)}.
            </p>
          </div>
        )}
        <p className="text-sm">{text}</p>
        {state === "waiting" && timeoutAt.current && (
          <p className="text-xs text-muted-foreground">Stops waiting in {secondsLeft(timeoutAt.current, now)} s.</p>
        )}
        {connection && <p className="text-xs text-warning">{connection}</p>}
        <FormError>{error}</FormError>
        <div className="flex gap-2">
          {state === "waiting" && (
            <Button type="button" variant="outline" size="sm" onClick={stopWaiting}>
              Cancel
            </Button>
          )}
          {(state === "not_paid" || state === "timed_out") && (
            <>
              <Button type="button" size="sm" onClick={again}>
                Try again
              </Button>
              <Button type="button" variant="ghost" size="sm" onClick={onClose}>
                Take payment another way
              </Button>
            </>
          )}
        </div>
      </div>
    );
  }

  return (
    <form className="grid gap-2 rounded-xl bg-muted/60 p-3" onSubmit={ask} aria-label="Request payment">
      <p className="text-sm font-medium">
        Request payment through {gateway.name}
        {gateway.mode === "test" && <span className="ml-1 text-xs text-warning">(test mode: no real money)</span>}
      </p>
      {qr && (
        <fieldset className="grid gap-1">
          <legend className="text-sm">How the customer pays</legend>
          <label className="flex items-center gap-2 text-sm">
            <input type="radio" name="pp-way" value="momo" checked={form.way === "momo"} onChange={set("way")} />
            Prompt on their MoMo phone
          </label>
          <label className="flex items-center gap-2 text-sm">
            <input type="radio" name="pp-way" value="link" checked={form.way === "link"} onChange={set("way")} />
            QR code: they scan it and pay by {linkMethodsText(gateway)}
          </label>
        </fieldset>
      )}
      <div className="grid gap-1.5">
        <Label htmlFor="pp-amount">Amount</Label>
        <MoneyInput id="pp-amount" value={form.amount} onValueChange={(amount) => setForm((f) => ({ ...f, amount }))} />
      </div>
      {form.way !== "link" && (
        <>
          <div className="grid gap-1.5">
            <Label htmlFor="pp-network">Customer&apos;s network</Label>
            <select id="pp-network" className={selectClass} value={form.network} onChange={set("network")}>
              {(gateway.channels?.momo ?? []).map((n) => (
                <option key={n} value={n}>
                  {NETWORK_LABELS[n] ?? n}
                </option>
              ))}
            </select>
          </div>
          <div className="grid gap-1.5">
            <Label htmlFor="pp-phone">Customer&apos;s mobile money number</Label>
            <Input id="pp-phone" inputMode="tel" autoComplete="off" value={form.phone} onChange={set("phone")} />
          </div>
        </>
      )}
      <div className="grid gap-1.5">
        <Label htmlFor="pp-email">
          Customer&apos;s email {gateway.needs_email ? "" : <span className="font-normal text-muted-foreground">(optional)</span>}
        </Label>
        <Input id="pp-email" type="email" autoComplete="off" value={form.email} onChange={set("email")} />
        {gateway.needs_email && (
          <p className="text-xs text-muted-foreground">
            {gateway.name} needs one. Only if the customer has one: never make one up.
          </p>
        )}
      </div>
      <FormError>{error}</FormError>
      <div className="flex gap-2">
        <Button type="submit" size="sm" disabled={asking}>
          {asking ? "Asking…" : form.way === "link" ? "Show the QR code" : "Ask the customer to pay"}
        </Button>
        <Button type="button" variant="ghost" size="sm" onClick={onClose} disabled={asking}>
          Close
        </Button>
      </div>
    </form>
  );
}
