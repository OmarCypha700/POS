"use client";

import Big from "big.js";
import { useEffect, useState } from "react";

import { FormError } from "@/components/form-field";
import { Button } from "@/components/ui/button";
import { Input } from "@/components/ui/input";
import { Label } from "@/components/ui/label";
import { formatMoney, parseAmount } from "@/domain/money";
import { cashDifference } from "@/domain/shift";
import { hasDrawer, safely, useHardwareSettings } from "@/features/hardware/desktop-hardware";
import { useSync } from "@/features/sync/sync-provider";
import { heldSales } from "@/offline/sales/held";
import { currentShift, REASON_MAX, shiftFigures } from "@/offline/shifts/shifts";

export const KIND_LABELS = { pay_in: "Cash in", payout: "Cash out", drop: "Drop to safe" };

const time = (iso) => new Date(iso).toLocaleTimeString([], { hour: "2-digit", minute: "2-digit" });

/** The shift open on this till and its live figures; refreshed after every save here. */
export function useOpenShift() {
  const { repo, till, shiftVersion } = useSync();
  const registerId = till.context?.register_id;
  const [state, setState] = useState({ loading: true, shift: null, figures: null });
  useEffect(() => {
    let cancelled = false;
    (async () => {
      const shift = await currentShift(repo, registerId);
      const figures = shift ? await shiftFigures(repo, shift) : null;
      if (!cancelled) setState({ loading: false, shift, figures });
    })();
    return () => {
      cancelled = true;
    };
  }, [repo, registerId, shiftVersion]);
  return state;
}

/**
 * Till shift controls above the checkout (step 4.1, doc 16 D3). With shifts on and no shift
 * open, it asks for the float; selling is never blocked. With a shift open: cash in, cash
 * out, drop to the safe and close. Works offline.
 */
export function ShiftBar() {
  const { till } = useSync();
  const { loading, shift, figures } = useOpenShift();
  const [panel, setPanel] = useState(null); // null | "pay_in" | "payout" | "drop" | "close"
  const [closed, setClosed] = useState(null);
  const permissions = till.context?.permissions ?? [];
  const operates = permissions.includes("cash_management.shift.operate");
  const currency = till.context?.currency;

  if (loading || !operates) return null;
  if (closed) return <ClosedSummary shift={closed} currency={currency} onDone={() => setClosed(null)} />;
  if (!shift) return till.context.shifts_on ? <OpenShiftCard currency={currency} /> : null;

  return (
    <section aria-labelledby="shift-heading" className="no-print grid gap-2 rounded-xl border bg-card shadow-card p-3 text-sm">
      <div className="flex flex-wrap items-center gap-x-4 gap-y-2">
        <h2 id="shift-heading" className="font-semibold">
          Shift open since {time(shift.opened_at)}
        </h2>
        <span data-testid="shift-expected">
          Cash expected in the drawer: <strong>{formatMoney(figures.expected, currency)}</strong>
        </span>
        <div className="flex flex-wrap gap-1 sm:ml-auto">
          {Object.entries(KIND_LABELS).map(([kind, label]) => (
            <Button key={kind} type="button" size="sm" variant={panel === kind ? "default" : "outline"}
              aria-expanded={panel === kind} onClick={() => setPanel(panel === kind ? null : kind)}>
              {label}
            </Button>
          ))}
          <Button type="button" size="sm" variant={panel === "close" ? "default" : "outline"}
            aria-expanded={panel === "close"} onClick={() => setPanel(panel === "close" ? null : "close")}>
            Close shift
          </Button>
        </div>
      </div>
      {panel && panel !== "close" && (
        <CashMoveForm key={panel} kind={panel} currency={currency} onDone={() => setPanel(null)} />
      )}
      {panel === "close" && (
        <CloseShiftForm figures={figures} currency={currency}
          onClosed={(result) => { setPanel(null); setClosed(result); }} />
      )}
    </section>
  );
}

function OpenShiftCard({ currency }) {
  const { startShift } = useSync();
  const [amount, setAmount] = useState("");
  const [error, setError] = useState("");
  const [busy, setBusy] = useState(false);

  async function submit(event) {
    event.preventDefault();
    setBusy(true);
    setError("");
    try {
      await startShift(amount.trim() === "" ? "0" : amount);
    } catch (err) {
      setError(err.message || "The shift could not be opened.");
    } finally {
      setBusy(false);
    }
  }

  return (
    <form onSubmit={submit} aria-labelledby="open-shift-heading"
      className="no-print grid gap-2 rounded-xl border border-highlight/45 bg-highlight/10 p-3 text-sm">
      <h2 id="open-shift-heading" className="font-semibold">Open the till</h2>
      <p>Count the cash in the drawer before the first sale. You can still sell without opening a shift.</p>
      <div className="flex flex-wrap items-end gap-2">
        <div className="grid gap-1">
          <Label htmlFor="opening-float">Cash in the drawer now ({currency})</Label>
          <Input id="opening-float" inputMode="decimal" className="w-40" value={amount}
            onChange={(e) => setAmount(e.target.value)} placeholder="0.00" autoComplete="off" />
        </div>
        <Button type="submit" disabled={busy}>{busy ? "Opening…" : "Open shift"}</Button>
      </div>
      <FormError>{error}</FormError>
    </form>
  );
}

const MOVE_HINTS = {
  pay_in: "Cash put into the drawer, e.g. change brought from the bank.",
  payout: "Cash taken from the drawer to pay for something, e.g. a porter. Record supplies and bills as expenses.",
  drop: "Cash taken to the safe or handed to the owner during the shift.",
};

function CashMoveForm({ kind, currency, onDone }) {
  const { moveCash } = useSync();
  const [amount, setAmount] = useState("");
  const [reason, setReason] = useState("");
  const [error, setError] = useState("");
  const [busy, setBusy] = useState(false);

  async function submit(event) {
    event.preventDefault();
    setBusy(true);
    setError("");
    try {
      await moveCash({ kind, amount, reason });
      onDone();
    } catch (err) {
      setError(err.message || "Could not be saved.");
    } finally {
      setBusy(false);
    }
  }

  return (
    <form onSubmit={submit} className="grid gap-2 border-t pt-2" aria-label={KIND_LABELS[kind]}>
      <p className="text-muted-foreground">{MOVE_HINTS[kind]}</p>
      <div className="flex flex-wrap items-end gap-2">
        <div className="grid gap-1">
          <Label htmlFor="move-amount">Amount ({currency})</Label>
          <Input id="move-amount" inputMode="decimal" className="w-32" value={amount}
            onChange={(e) => setAmount(e.target.value)} autoComplete="off" autoFocus />
        </div>
        <div className="grid flex-1 gap-1">
          <Label htmlFor="move-reason">{kind === "drop" ? "Note (optional)" : "What for"}</Label>
          <Input id="move-reason" value={reason} maxLength={REASON_MAX}
            onChange={(e) => setReason(e.target.value)} autoComplete="off" />
        </div>
        <Button type="submit" disabled={busy}>{busy ? "Saving…" : "Save"}</Button>
        <Button type="button" variant="ghost" onClick={onDone}>Cancel</Button>
      </div>
      <FormError>{error}</FormError>
    </form>
  );
}

/** Rows of the cash-expected breakdown, shared by the till and the managers' page. */
export function FigureRows({ figures, currency }) {
  const rows = [
    ["Opening float", figures.opening_float, ""],
    [`Cash sales (${figures.sales_count}), after change`, figures.cash_sales, "+"],
    ["Cash debt payments", figures.cash_debt_payments, "+"],
    ["Cash in", figures.pay_ins, "+"],
    ["Cash out", figures.payouts, "−"],
    ["Drops to safe", figures.drops, "−"],
    ["Cash expenses", figures.cash_expenses, "−"],
  ];
  return (
    <dl className="grid grid-cols-[1fr_auto] gap-x-4 gap-y-1">
      {rows.map(([label, value, sign]) => (
        <div key={label} className="contents">
          <dt>{label}</dt>
          <dd className="text-right tabular-nums">{sign} {formatMoney(value, currency)}</dd>
        </div>
      ))}
      <dt className="border-t pt-1 font-semibold">Cash expected</dt>
      <dd className="border-t pt-1 text-right font-semibold tabular-nums">{formatMoney(figures.expected, currency)}</dd>
    </dl>
  );
}

export function differenceText(difference, currency) {
  const value = new Big(difference);
  if (value.eq(0)) return "The count matches.";
  const amount = formatMoney(value.abs().toFixed(), currency);
  return value.lt(0) ? `${amount} short` : `${amount} over`;
}

function CloseShiftForm({ figures, currency, onClosed }) {
  const { endShift, repo, till } = useSync();
  const [held, setHeld] = useState(0);
  useEffect(() => {
    let cancelled = false;
    heldSales(repo, till.context.register_id).then((rows) => !cancelled && setHeld(rows.length));
    return () => {
      cancelled = true;
    };
  }, [repo, till.context.register_id]);
  const [counted, setCounted] = useState("");
  const [note, setNote] = useState("");
  const [error, setError] = useState("");
  const [busy, setBusy] = useState(false);
  const parsed = parseAmount(counted, currency);
  const difference = parsed === null ? null : cashDifference({ currency, counted: parsed, expected: figures.expected });

  async function submit(event) {
    event.preventDefault();
    if (parsed === null) {
      setError("Enter the cash you counted in the drawer.");
      return;
    }
    setBusy(true);
    setError("");
    try {
      onClosed(await endShift({ countedCash: counted, note }));
    } catch (err) {
      setError(err.message || "The shift could not be closed.");
      setBusy(false);
    }
  }

  return (
    <form onSubmit={submit} className="grid gap-3 border-t pt-2" aria-label="Close shift">
      <FigureRows figures={figures} currency={currency} />
      <div className="grid gap-1">
        <Label htmlFor="counted-cash">Cash counted in the drawer ({currency})</Label>
        <Input id="counted-cash" inputMode="decimal" className="w-40" value={counted}
          onChange={(e) => setCounted(e.target.value)} autoComplete="off" autoFocus />
      </div>
      {difference !== null && (
        <p data-testid="close-difference"
          className={new Big(difference).lt(0) ? "font-medium text-destructive" : "font-medium"}>
          {differenceText(difference, currency)}
        </p>
      )}
      <div className="grid gap-1">
        <Label htmlFor="close-note">Note (optional)</Label>
        <Input id="close-note" value={note} maxLength={REASON_MAX} onChange={(e) => setNote(e.target.value)} />
      </div>
      <p className="text-muted-foreground">
        The difference is recorded and shown to managers. It cannot be changed after closing.
      </p>
      {held > 0 && (
        <p role="alert" className="text-warning" data-testid="held-at-close">
          {held === 1 ? "1 held sale is" : `${held} held sales are`} still waiting on this till.
          Closing the shift removes {held === 1 ? "it" : "them"}; finish {held === 1 ? "it" : "them"} first if the
          customer is still here.
        </p>
      )}
      <FormError>{error}</FormError>
      <div><Button type="submit" disabled={busy}>{busy ? "Closing…" : "Close shift"}</Button></div>
    </form>
  );
}

function ClosedSummary({ shift, currency, onDone }) {
  return (
    <section aria-labelledby="closed-heading" className="no-print grid gap-2 rounded-xl border bg-card shadow-card p-3 text-sm">
      <h2 id="closed-heading" className="font-semibold">Shift closed</h2>
      <p>
        Expected {formatMoney(shift.expected_cash, currency)}, counted {formatMoney(shift.counted_cash, currency)}:{" "}
        <strong data-testid="closed-difference">{differenceText(shift.difference, currency)}</strong>
      </p>
      <p className="text-muted-foreground">
        The server checks the figures again when this is sent. Hand over or bank the cash as usual.
      </p>
      <div><Button type="button" variant="outline" onClick={onDone}>Done</Button></div>
    </section>
  );
}

/**
 * Open the cash drawer without a sale (step 7.5, ADR-054): for people allowed to
 * (cash_management.drawer.open), on a desktop with a drawer. Every opening is recorded,
 * offline too, and shows on the shift and in the audit log.
 */
export function OpenDrawer() {
  const { till, drawerOpened } = useSync();
  const { hardware, settings } = useHardwareSettings();
  const [open, setOpen] = useState(false);
  const [note, setNote] = useState("");
  const [busy, setBusy] = useState(false);
  const [message, setMessage] = useState("");
  const [error, setError] = useState("");
  const allowed = (till.context?.permissions ?? []).includes("cash_management.drawer.open");
  if (!hardware || !allowed || !hasDrawer(settings)) return null;

  async function submit(event) {
    event.preventDefault();
    setBusy(true);
    setError("");
    setMessage("");
    const result = await safely(() => hardware.openDrawer(), "The cash drawer didn't open.");
    if (!result.ok) {
      setError(result.problem);
      setBusy(false);
      return;
    }
    try {
      await drawerOpened({ reason: "no_sale", note });
      setMessage("Drawer opened. This is recorded.");
      setNote("");
      setOpen(false);
    } catch (err) {
      setError(`The drawer opened, but this till couldn't record it: ${err.message}`);
    } finally {
      setBusy(false);
    }
  }

  return (
    <section aria-label="Cash drawer" className="no-print grid gap-2 rounded-xl border bg-card shadow-card p-3 text-sm">
      <div className="flex flex-wrap items-center gap-2">
        <Button type="button" size="sm" variant={open ? "default" : "outline"} aria-expanded={open}
          onClick={() => { setOpen(!open); setMessage(""); setError(""); }}>
          Open drawer
        </Button>
        {message && <span role="status" className="text-muted-foreground">{message}</span>}
      </div>
      {open && (
        <form onSubmit={submit} className="flex flex-wrap items-end gap-2 border-t pt-2" aria-label="Open drawer without a sale">
          <div className="grid flex-1 gap-1">
            <Label htmlFor="drawer-note">Why (optional)</Label>
            <Input id="drawer-note" value={note} maxLength={REASON_MAX} placeholder="e.g. change for a customer"
              onChange={(e) => setNote(e.target.value)} autoComplete="off" autoFocus />
          </div>
          <Button type="submit" disabled={busy}>{busy ? "Opening…" : "Open the drawer"}</Button>
        </form>
      )}
      {open && <p className="text-muted-foreground">Opening the drawer without a sale is recorded with your name.</p>}
      <FormError>{error}</FormError>
    </section>
  );
}
