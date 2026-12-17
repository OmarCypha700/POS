"use client";

import Big from "big.js";
import { createContext, useCallback, useContext, useEffect, useMemo, useState } from "react";

import { Dialog } from "@/components/dialog";
import { FormError } from "@/components/form-field";
import { MoneyInput } from "@/components/money-input";
import { Button } from "@/components/ui/button";
import { Input } from "@/components/ui/input";
import { Label } from "@/components/ui/label";
import { formatMoney, parseAmount } from "@/domain/money";
import { cashDifference } from "@/domain/shift";
import { hasDrawer, safely, useHardwareSettings } from "@/features/hardware/desktop-hardware";
import { useNotify } from "@/features/notifications/notifications";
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

const ShiftUi = createContext(null);

/** Which shift dialog is showing ("open" | "manage" | null), shared by the chip above the
 * till and the checkout, which opens it when a cash sale needs a shift. */
export function useShiftUi() {
  const ui = useContext(ShiftUi);
  if (!ui) throw new Error("useShiftUi needs a ShiftUiProvider");
  return ui;
}

export function ShiftUiProvider({ children }) {
  const [dialog, setDialog] = useState(null);
  const show = useCallback((name) => setDialog(name), []);
  const hide = useCallback(() => setDialog(null), []);
  const value = useMemo(() => ({ dialog, show, hide }), [dialog, show, hide]);
  return (
    <ShiftUi.Provider value={value}>
      {children}
      <ShiftDialogs />
    </ShiftUi.Provider>
  );
}

/**
 * The shift on the checkout (step 4.1, doc 16 D3): one slim line, not a card. It says
 * whether a shift is open and what the drawer should hold; everything else (the float, cash
 * in and out, the count at closing) is in a dialog the cashier opens when needed. Works offline.
 */
export function ShiftBar() {
  const { till } = useSync();
  const { show } = useShiftUi();
  const { loading, shift, figures } = useOpenShift();
  const operates = (till.context?.permissions ?? []).includes("cash_management.shift.operate");
  const currency = till.context?.currency;
  if (loading || !operates) return null;
  if (!shift) {
    if (!till.context.shifts_on) return null;
    const needed = till.context.require_shift_for_cash;
    return (
      <button
        type="button"
        onClick={() => show("open")}
        className={`no-print flex min-h-10 items-center gap-2 rounded-xl border px-3 text-left text-sm hover:bg-muted focus-visible:ring-3 focus-visible:ring-ring/40 focus-visible:outline-none ${
          needed ? "border-highlight/45 bg-highlight/10" : "bg-card"
        }`}
        data-testid="shift-chip"
      >
        <span aria-hidden="true" className="size-2 rounded-full bg-muted-foreground" />
        <span className="font-medium">No shift open</span>
        <span className="text-muted-foreground">{needed ? "Open one to take cash" : "Open the till"}</span>
        <span className="ml-auto font-medium text-primary">Open shift</span>
      </button>
    );
  }
  return (
    <button
      type="button"
      onClick={() => show("manage")}
      aria-haspopup="dialog"
      className="no-print flex min-h-10 items-center gap-2 rounded-xl border bg-card px-3 text-left text-sm hover:bg-muted focus-visible:ring-3 focus-visible:ring-ring/40 focus-visible:outline-none"
      data-testid="shift-chip"
    >
      <span aria-hidden="true" className="size-2 rounded-full bg-success" />
      <span className="font-medium">Shift open</span>
      <span className="hidden text-muted-foreground sm:inline">since {time(shift.opened_at)}</span>
      <span className="ml-auto" data-testid="shift-expected">
        Drawer <strong className="tabular-nums">{formatMoney(figures.expected, currency)}</strong>
      </span>
    </button>
  );
}

function ShiftDialogs() {
  const { till } = useSync();
  const { dialog, hide } = useShiftUi();
  const { shift } = useOpenShift();
  const currency = till.context?.currency;
  return (
    <>
      <Dialog
        open={dialog === "open"}
        onClose={hide}
        title="Open the till"
        description="Count the cash in the drawer before the first sale."
      >
        {dialog === "open" && <OpenShiftForm onDone={hide} currency={currency} />}
      </Dialog>
      <Dialog
        open={dialog === "manage"}
        onClose={hide}
        title="Shift"
        description={shift ? `Open since ${time(shift.opened_at)}` : undefined}
      >
        {dialog === "manage" && <ManageShift currency={currency} onDone={hide} />}
      </Dialog>
    </>
  );
}

function OpenShiftForm({ currency, onDone }) {
  const { startShift } = useSync();
  const notify = useNotify();
  const [amount, setAmount] = useState("");
  const [error, setError] = useState("");
  const [busy, setBusy] = useState(false);

  async function submit(event) {
    event.preventDefault();
    setBusy(true);
    setError("");
    try {
      await startShift(amount.trim() === "" ? "0" : amount);
      notify({ title: "Shift opened", body: `Float ${formatMoney(amount.trim() === "" ? "0" : amount, currency)} counted in.`, tone: "success" });
      onDone();
    } catch (err) {
      setError(err.message || "The shift could not be opened.");
      setBusy(false);
    }
  }

  return (
    <form onSubmit={submit} className="grid gap-3" aria-label="Open shift">
      <div className="grid gap-1">
        <Label htmlFor="opening-float">Cash in the drawer now ({currency})</Label>
        <MoneyInput id="opening-float" value={amount} onValueChange={setAmount} placeholder="0.00" autoFocus />
        <p className="text-xs text-muted-foreground">Numbers only. Leave it empty if the drawer is empty.</p>
      </div>
      <FormError>{error}</FormError>
      <div className="flex gap-2">
        <Button type="submit" disabled={busy}>{busy ? "Opening…" : "Open shift"}</Button>
        <Button type="button" variant="ghost" onClick={onDone}>Not now</Button>
      </div>
    </form>
  );
}

/** Inside the dialog: the figures and the actions; choosing one swaps in its form. */
function ManageShift({ currency, onDone }) {
  const { figures } = useOpenShift();
  const [view, setView] = useState("menu"); // "menu" | a cash-move kind | "close" | "closed"
  const [closed, setClosed] = useState(null);
  // Closing the shift removes it from the till, so the summary does not need the figures.
  if (view === "closed" && closed) {
    return <ClosedSummary shift={closed} currency={currency} onDone={onDone} />;
  }
  if (!figures) return null;
  if (view === "close") {
    return (
      <CloseShiftForm figures={figures} currency={currency} onBack={() => setView("menu")}
        onClosed={(result) => { setClosed(result); setView("closed"); }} />
    );
  }
  if (view !== "menu") {
    return <CashMoveForm key={view} kind={view} currency={currency} onDone={() => setView("menu")} />;
  }
  return (
    <div className="grid gap-3">
      <FigureRows figures={figures} currency={currency} />
      <div className="grid grid-cols-3 gap-2">
        {Object.entries(KIND_LABELS).map(([kind, label]) => (
          <Button key={kind} type="button" variant="outline" size="sm" className="h-10" onClick={() => setView(kind)}>
            {label}
          </Button>
        ))}
      </div>
      <Button type="button" variant="secondary" onClick={() => setView("close")}>Close shift</Button>
    </div>
  );
}

const MOVE_HINTS = {
  pay_in: "Cash put into the drawer, e.g. change brought from the bank.",
  payout: "Cash taken from the drawer to pay for something, e.g. a porter. Record supplies and bills as expenses.",
  drop: "Cash taken to the safe or handed to the owner during the shift.",
};

function CashMoveForm({ kind, currency, onDone }) {
  const { moveCash } = useSync();
  const notify = useNotify();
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
      notify({ title: `${KIND_LABELS[kind]} saved`, body: formatMoney(amount, currency), tone: "success" });
      onDone();
    } catch (err) {
      setError(err.message || "Could not be saved.");
      setBusy(false);
    }
  }

  return (
    <form onSubmit={submit} className="grid gap-3" aria-label={KIND_LABELS[kind]}>
      <p className="font-medium">{KIND_LABELS[kind]}</p>
      <p className="text-muted-foreground">{MOVE_HINTS[kind]}</p>
      <div className="grid gap-1">
        <Label htmlFor="move-amount">Amount ({currency})</Label>
        <MoneyInput id="move-amount" value={amount} onValueChange={setAmount} autoFocus />
      </div>
      <div className="grid gap-1">
        <Label htmlFor="move-reason">{kind === "drop" ? "Note (optional)" : "What for"}</Label>
        <Input id="move-reason" value={reason} maxLength={REASON_MAX}
          onChange={(e) => setReason(e.target.value)} autoComplete="off" />
      </div>
      <FormError>{error}</FormError>
      <div className="flex gap-2">
        <Button type="submit" disabled={busy}>{busy ? "Saving…" : "Save"}</Button>
        <Button type="button" variant="ghost" onClick={onDone}>Back</Button>
      </div>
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


function CloseShiftForm({ figures, currency, onClosed, onBack }) {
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
    <form onSubmit={submit} className="grid gap-3" aria-label="Close shift">
      <FigureRows figures={figures} currency={currency} />
      <div className="grid gap-1">
        <Label htmlFor="counted-cash">Cash counted in the drawer ({currency})</Label>
        <MoneyInput id="counted-cash" value={counted} onValueChange={setCounted} autoFocus />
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
      <div className="flex gap-2">
        <Button type="submit" disabled={busy}>{busy ? "Closing…" : "Close shift"}</Button>
        <Button type="button" variant="ghost" onClick={onBack}>Back</Button>
      </div>
    </form>
  );
}

function ClosedSummary({ shift, currency, onDone }) {
  return (
    <div className="grid gap-3">
      <p className="font-medium">Shift closed</p>
      <p>
        Expected {formatMoney(shift.expected_cash, currency)}, counted {formatMoney(shift.counted_cash, currency)}:{" "}
        <strong data-testid="closed-difference">{differenceText(shift.difference, currency)}</strong>
      </p>
      <p className="text-muted-foreground">
        The server checks the figures again when this is sent. Hand over or bank the cash as usual.
      </p>
      <div><Button type="button" data-autofocus onClick={onDone}>Done</Button></div>
    </div>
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
        <Button type="button" size="sm" variant="outline" aria-haspopup="dialog"
          onClick={() => { setOpen(true); setMessage(""); setError(""); }}>
          Open drawer
        </Button>
        {message && <span role="status" className="text-muted-foreground">{message}</span>}
      </div>
      <Dialog open={open} onClose={() => setOpen(false)} title="Open the drawer without a sale"
        description="Opening the drawer without a sale is recorded with your name.">
        <form onSubmit={submit} className="grid gap-3" aria-label="Open drawer without a sale">
          <div className="grid gap-1.5">
            <Label htmlFor="drawer-note">Why (optional)</Label>
            <Input id="drawer-note" value={note} maxLength={REASON_MAX} placeholder="e.g. change for a customer"
              onChange={(e) => setNote(e.target.value)} autoComplete="off" autoFocus />
          </div>
          <FormError>{error}</FormError>
          <div className="flex gap-2">
            <Button type="submit" disabled={busy}>{busy ? "Opening…" : "Open the drawer"}</Button>
            <Button type="button" variant="ghost" onClick={() => setOpen(false)}>Cancel</Button>
          </div>
        </form>
      </Dialog>
      <FormError>{!open && error}</FormError>
    </section>
  );
}
