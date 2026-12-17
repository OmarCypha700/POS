"use client";

import { Dialog } from "@/components/dialog";
import { CardsScreenSkeleton } from "@/components/skeleton-screens";
import { CalendarOff } from "lucide-react";
import { useCallback, useEffect, useState } from "react";

import { DataTable } from "@/components/data-table";
import { FormError, FormField } from "@/components/form-field";
import { Button } from "@/components/ui/button";
import { Card, CardContent, CardDescription, CardHeader, CardTitle } from "@/components/ui/card";
import { Input } from "@/components/ui/input";
import { Label } from "@/components/ui/label";
import { formatMoney } from "@/domain/money";
import { businessDate, DEFAULT_TIME_ZONE } from "@/domain/time";
import { useSync } from "@/features/sync/sync-provider";
import { errorMessage } from "@/lib/errors";
import { api } from "@/services/api/client";

import { describeSchedule, estimateBody, METHOD_LABELS, scheduleBody, scheduleState, wayLabel } from "./fees-logic";

const selectClass = "h-10 rounded-lg border bg-card pl-3 text-sm shadow-xs";
const STATE_LABELS = { current: "Applies now", ended: "Ended", later: "Starts later" };

/**
 * Payment fees (step 6.6, doc 21 §5.6): what the business's providers charge, as the business
 * checked it. We supply no rates. Fees never change once entered: end a schedule and enter a
 * new one. "What payments cost" on the Payments page uses these for fees the provider did not
 * report.
 */
export function Fees() {
  const { till, online } = useSync();
  const [schedules, setSchedules] = useState(null);
  const [ways, setWays] = useState([]);
  const [error, setError] = useState("");
  const [changed, setChanged] = useState(0);
  const refresh = useCallback(() => setChanged((n) => n + 1), []);
  const currency = till.context?.currency ?? "GHS";
  const today = businessDate(new Date(), till.context?.timezone || DEFAULT_TIME_ZONE);

  useEffect(() => {
    if (!online) return undefined;
    let cancelled = false;
    Promise.all([api.get("/api/v1/fee-schedules?page_size=200"), api.get("/api/v1/fee-schedules/ways")]).then(
      ([list, found]) => {
        if (cancelled) return;
        setSchedules(list.results);
        setWays(found);
        setError("");
      },
      (err) => !cancelled && setError(errorMessage(err)),
    );
    return () => {
      cancelled = true;
    };
  }, [online, changed]);

  if (!till.context) return <CardsScreenSkeleton cards={3} />;
  return (
    <section className="grid gap-4">
      <div>
        <h1 className="text-2xl font-semibold sm:text-[1.75rem]">Payment fees</h1>
        <p className="max-w-2xl text-sm text-muted-foreground">
          What your payment providers charge you, as you checked it with them. We do not supply any rates. Fees
          cannot be changed once saved: to change them, end the old schedule and enter a new one.
        </p>
      </div>
      {!online && <p className="text-sm text-muted-foreground">Fee schedules need a connection.</p>}
      <FormError>{error}</FormError>
      {online && ways.length > 0 && <AddSchedule ways={ways} currency={currency} today={today} onSaved={refresh} />}
      {schedules && (
        <ScheduleList schedules={schedules} ways={ways} currency={currency} today={today} onChanged={refresh} />
      )}
      {schedules && schedules.length > 0 && <Estimate schedules={schedules} ways={ways} currency={currency} today={today} />}
    </section>
  );
}

function AddSchedule({ ways, currency, today, onSaved }) {
  const blank = {
    provider: "",
    method: "",
    rate: "",
    fixed: "",
    cap: "",
    minimum: "",
    from: today,
    to: "",
    source: "",
    checkedOn: today,
    note: "",
  };
  const [form, setForm] = useState(blank);
  const [busy, setBusy] = useState(false);
  const [error, setError] = useState("");
  const [saved, setSaved] = useState("");
  const set = (key) => (e) => setForm((f) => ({ ...f, [key]: e.target.value }));
  const methods = ways.find((w) => w.provider === form.provider)?.methods ?? [];

  async function save(event) {
    event.preventDefault();
    const { problem, body } = scheduleBody(form, currency, today);
    if (problem) {
      setError(problem);
      return;
    }
    setBusy(true);
    setError("");
    try {
      await api.post("/api/v1/fee-schedules", body);
      setForm(blank);
      setSaved("Saved.");
      onSaved();
    } catch (err) {
      setError(errorMessage(err));
    } finally {
      setBusy(false);
    }
  }

  return (
    <Card>
      <CardHeader>
        <CardTitle>Enter fees</CardTitle>
        <CardDescription>
          Copy them from the provider&apos;s own pricing page, contract or statement, and say where you found them.
          Leave a box empty when there is no such charge.
        </CardDescription>
      </CardHeader>
      <CardContent>
        <form onSubmit={save} className="grid gap-3 sm:grid-cols-2" aria-label="Enter fees">
          <div className="grid gap-1.5">
            <Label htmlFor="fee-provider">Paid through</Label>
            <select
              id="fee-provider"
              className={selectClass}
              value={form.provider}
              onChange={(e) => setForm((f) => ({ ...f, provider: e.target.value, method: "" }))}
            >
              {ways.map((w) => (
                <option key={w.provider} value={w.provider}>
                  {w.name}
                </option>
              ))}
            </select>
          </div>
          <div className="grid gap-1.5">
            <Label htmlFor="fee-method">Way of paying</Label>
            <select id="fee-method" className={selectClass} value={form.method} onChange={set("method")}>
              <option value="">Choose…</option>
              {methods.map((m) => (
                <option key={m} value={m}>
                  {METHOD_LABELS[m] ?? m}
                </option>
              ))}
            </select>
          </div>
          <FormField id="fee-rate" label="Rate (%)" inputMode="decimal" value={form.rate} onChange={set("rate")} hint="e.g. 1.5 for 1.5 %. 0 if there is none." />
          <FormField id="fee-fixed" label={`Fixed amount per payment (${currency})`} inputMode="decimal" value={form.fixed} onChange={set("fixed")} />
          <FormField id="fee-minimum" label={`Least charged per payment (${currency})`} inputMode="decimal" value={form.minimum} onChange={set("minimum")} />
          <FormField id="fee-cap" label={`Most charged per payment (${currency})`} inputMode="decimal" value={form.cap} onChange={set("cap")} />
          <FormField id="fee-from" label="First day it applies" type="date" value={form.from} onChange={set("from")} />
          <FormField id="fee-to" label="Last day (empty if it still applies)" type="date" value={form.to} onChange={set("to")} />
          <FormField
            id="fee-source"
            label="Where you checked"
            value={form.source}
            maxLength={300}
            onChange={set("source")}
            hint="e.g. the provider's pricing page, or a letter from them."
          />
          <FormField id="fee-checked" label="Day you checked" type="date" max={today} value={form.checkedOn} onChange={set("checkedOn")} />
          <FormField id="fee-note" label="Note (optional)" value={form.note} maxLength={300} onChange={set("note")} />
          <div className="grid gap-1 sm:col-span-2">
            <FormError>{error}</FormError>
            {saved && !error && (
              <p role="status" className="text-sm text-muted-foreground">
                {saved}
              </p>
            )}
            <div>
              <Button type="submit" disabled={busy}>
                {busy ? "Saving…" : "Save fees"}
              </Button>
            </div>
          </div>
        </form>
      </CardContent>
    </Card>
  );
}

function ScheduleList({ schedules, ways, currency, today, onChanged }) {
  const [ending, setEnding] = useState(null); // the schedule being ended
  if (!schedules.length) {
    return <p className="text-sm text-muted-foreground">No fees entered yet. Until you enter some, no fees are counted.</p>;
  }
  const applies = (s) => (
    <>
      {s.effective_from} to {s.effective_to ?? "now"}
      <span className="block text-xs text-muted-foreground">{STATE_LABELS[scheduleState(s, today)]}</span>
    </>
  );
  const stale = (s) =>
    s.stale && <span className="block text-xs font-medium text-warning">Checked over 6 months ago: check again</span>;
  return (
    <Card>
      <CardHeader>
        <CardTitle>Fee schedules</CardTitle>
        <CardDescription>Newest first. Fees checked over 6 months ago are marked: check them again.</CardDescription>
      </CardHeader>
      <CardContent>
        <DataTable
          label="Fee schedules"
          bare
          columns={[
            {
              id: "way",
              header: "Way of paying",
              className: "min-w-32",
              sortValue: (s) => wayLabel(s, ways),
              cell: (s) => (
                <>
                  <span className="font-medium">{wayLabel(s, ways)}</span>
                  <span className="block text-muted-foreground sm:hidden">{describeSchedule(s, currency)}</span>
                  <span className="mt-1 block sm:hidden">{applies(s)}</span>
                  <span className="md:hidden">{stale(s)}</span>
                </>
              ),
            },
            {
              id: "fees",
              header: "Fees",
              hideBelow: "sm",
              cell: (s) => (
                <>
                  {describeSchedule(s, currency)}
                  {s.note && <span className="block text-xs text-muted-foreground">{s.note}</span>}
                </>
              ),
            },
            { id: "applies", header: "Applies", hideBelow: "sm", sortValue: (s) => s.effective_from, cell: applies },
            {
              id: "checked",
              header: "Checked",
              hideBelow: "md",
              sortValue: (s) => s.checked_on,
              cell: (s) => (
                <>
                  {s.checked_on}: {s.source}
                  {stale(s)}
                </>
              ),
            },
          ]}
          rows={schedules}
          rowKey={(s) => s.id}
          actions={(s) =>
            s.effective_to
              ? []
              : [
                  {
                    label: "End",
                    name: `End the ${wayLabel(s, ways)} fees`,
                    icon: CalendarOff,
                    active: ending === s.id,
                    onClick: () => setEnding((id) => (id === s.id ? null : s.id)),
                  },
                ]
          }
        />
        {ending && schedules.find((x) => x.id === ending) && (
          <EndSchedule
            s={schedules.find((x) => x.id === ending)}
            today={today}
            onClose={() => setEnding(null)}
            onSaved={() => {
              setEnding(null);
              onChanged();
            }}
          />
        )}
      </CardContent>
    </Card>
  );
}

function EndSchedule({ s, today, onClose, onSaved }) {
  const [end, setEnd] = useState(today);
  const [busy, setBusy] = useState(false);
  const [error, setError] = useState("");

  async function saveEnd() {
    setBusy(true);
    setError("");
    try {
      await api.patch(`/api/v1/fee-schedules/${s.id}`, { effective_to: end });
      onSaved();
    } catch (err) {
      setError(errorMessage(err));
    } finally {
      setBusy(false);
    }
  }

  return (
    <Dialog open onClose={onClose} title="End this fee schedule">
      <div className="grid gap-3">
        <div className="grid gap-1.5">
          <Label htmlFor={`end-${s.id}`}>Last day it applies</Label>
          <Input id={`end-${s.id}`} type="date" min={s.effective_from} value={end} onChange={(e) => setEnd(e.target.value)} />
        </div>
        <FormError>{error}</FormError>
        <div className="flex gap-2">
          <Button type="button" onClick={saveEnd} disabled={busy || !end}>
            {busy ? "Saving…" : "Save"}
          </Button>
          <Button type="button" variant="ghost" onClick={onClose} disabled={busy}>
            Cancel
          </Button>
        </div>
      </div>
    </Dialog>
  );
}

function Estimate({ schedules, ways, currency, today }) {
  const usable = schedules.filter((s) => scheduleState(s, today) === "current");
  const [amount, setAmount] = useState("100");
  const [parts, setParts] = useState([
    { schedule: "", share: "50" },
    { schedule: usable[0]?.id ?? "", share: "50" },
  ]);
  const [result, setResult] = useState(null);
  const [busy, setBusy] = useState(false);
  const [error, setError] = useState("");
  const setPart = (i, key) => (e) =>
    setParts((list) => list.map((p, j) => (j === i ? { ...p, [key]: e.target.value } : p)));

  async function work(event) {
    event.preventDefault();
    const { problem, body } = estimateBody(amount, parts, currency);
    if (problem) {
      setError(problem);
      return;
    }
    setBusy(true);
    setError("");
    try {
      setResult(await api.post("/api/v1/fee-schedules/estimate", body));
    } catch (err) {
      setError(errorMessage(err));
      setResult(null);
    } finally {
      setBusy(false);
    }
  }

  return (
    <Card>
      <CardHeader>
        <CardTitle>Try a payment mix</CardTitle>
        <CardDescription>
          How much a sale costs in fees if customers pay in these shares, and the price that would still leave you the
          amount after fees. Uses the fees that apply today. Nothing is saved.
        </CardDescription>
      </CardHeader>
      <CardContent>
        <form onSubmit={work} className="grid gap-3" aria-label="Try a payment mix">
          <FormField id="mix-amount" label={`Sale amount (${currency})`} inputMode="decimal" value={amount} onChange={(e) => setAmount(e.target.value)} />
          {parts.map((p, i) => (
            <div key={i} className="flex flex-wrap items-end gap-2">
              <div className="grid gap-1.5">
                <Label htmlFor={`mix-way-${i}`}>Way of paying</Label>
                <select id={`mix-way-${i}`} className={selectClass} value={p.schedule} onChange={setPart(i, "schedule")}>
                  <option value="">No fee (e.g. cash)</option>
                  {usable.map((s) => (
                    <option key={s.id} value={s.id}>
                      {wayLabel(s, ways)}: {describeSchedule(s, currency)}
                    </option>
                  ))}
                </select>
              </div>
              <div className="grid w-28 gap-1.5">
                <Label htmlFor={`mix-share-${i}`}>Share (%)</Label>
                <Input id={`mix-share-${i}`} inputMode="decimal" value={p.share} onChange={setPart(i, "share")} />
              </div>
              {parts.length > 1 && (
                <Button type="button" size="sm" variant="ghost" onClick={() => setParts((l) => l.filter((_, j) => j !== i))}>
                  Remove
                </Button>
              )}
            </div>
          ))}
          <div className="flex gap-2">
            {parts.length < 10 && (
              <Button type="button" variant="outline" onClick={() => setParts((l) => [...l, { schedule: "", share: "" }])}>
                Add a way of paying
              </Button>
            )}
            <Button type="submit" disabled={busy}>
              {busy ? "Working out…" : "Work it out"}
            </Button>
          </div>
          <FormError>{error}</FormError>
          {result && (
            <div role="status" className="grid gap-1 rounded-xl border bg-card shadow-card p-3 text-sm">
              <p>
                Fees on {formatMoney(result.amount, currency)}, on average:{" "}
                <strong>
                  {formatMoney(result.expected_fee, currency)} ({result.expected_fee_percent} %)
                </strong>
              </p>
              <p>
                Price that leaves you {formatMoney(result.amount, currency)} after fees:{" "}
                <strong>{formatMoney(result.price_to_keep_amount, currency)}</strong>
              </p>
              <p className="text-xs text-muted-foreground">
                Worked out from the fees you entered. Tax on fees is not included yet.
              </p>
            </div>
          )}
        </form>
      </CardContent>
    </Card>
  );
}
