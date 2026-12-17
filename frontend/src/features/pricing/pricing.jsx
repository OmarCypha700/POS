"use client";

import { CardsScreenSkeleton } from "@/components/skeleton-screens";
import { useCallback, useEffect, useState } from "react";

import { DataTable } from "@/components/data-table";
import { FormError } from "@/components/form-field";
import { Button } from "@/components/ui/button";
import { Card, CardContent, CardDescription, CardHeader, CardTitle } from "@/components/ui/card";
import { Input } from "@/components/ui/input";
import { Label } from "@/components/ui/label";
import { formatMoney } from "@/domain/money";
import { StaleLabelsNotice } from "@/features/labels/stale-labels-notice";
import { useSync } from "@/features/sync/sync-provider";
import { errorMessage } from "@/lib/errors";
import { api } from "@/services/api/client";

import {
  changeIds,
  LINE_STATUS,
  marginText,
  mixRows,
  ROUNDINGS,
  RUN_STATUS,
  runActions,
  runBody,
  STRATEGIES,
} from "./pricing-logic";

const selectClass = "h-10 rounded-lg border bg-card pl-3 text-sm shadow-xs";

/**
 * Pricing assistant (step 6.7, doc 21 §5.7): suggests prices that keep the profit or margin
 * after payment fees, from the business's own fee schedules and payment mix. Each run is kept
 * as it was. Nothing changes until someone other than the person who ran it approves; then
 * the new prices reach the tills at their next sync.
 */
export function Pricing() {
  const { till, online } = useSync();
  const context = till.context;
  const permissions = context?.permissions ?? [];
  const runs = permissions.includes("pricing.recommendation.run");
  const [list, setList] = useState(null);
  const [openId, setOpenId] = useState(null);
  const [error, setError] = useState("");
  const [changed, setChanged] = useState(0);
  const refresh = useCallback(() => setChanged((n) => n + 1), []);

  useEffect(() => {
    if (!online) return undefined;
    let cancelled = false;
    api.get("/api/v1/price-runs?page_size=50").then(
      (found) => !cancelled && (setList(found.results), setError("")),
      (err) => !cancelled && setError(errorMessage(err)),
    );
    return () => {
      cancelled = true;
    };
  }, [online, changed]);

  if (!context) return <CardsScreenSkeleton cards={2} />;
  const currency = context.currency ?? "GHS";
  return (
    <section className="grid gap-4">
      <div>
        <h1 className="text-2xl font-semibold sm:text-[1.75rem]">Pricing assistant</h1>
        <p className="max-w-2xl text-sm text-muted-foreground">
          Suggests prices that cover your payment fees, from the fees you entered and how your customers pay. This
          is planning, not a surcharge: every way of paying gets the same price. Nothing changes until a manager
          other than the person who ran it approves.
        </p>
      </div>
      {!online && <p className="text-sm text-muted-foreground">The pricing assistant needs a connection.</p>}
      <FormError>{error}</FormError>
      {online && runs && (
        <NewRun
          onDone={(run) => {
            setOpenId(run.id);
            refresh();
          }}
        />
      )}
      {list && (
        <Card>
          <CardHeader>
            <CardTitle>Runs</CardTitle>
          </CardHeader>
          <CardContent>
            {list.length === 0 ? (
              <p className="text-sm text-muted-foreground">No runs yet.</p>
            ) : (
              <ul className="grid gap-1 text-sm">
                {list.map((r) => (
                  <li key={r.id} className="flex flex-wrap items-center gap-2">
                    <Button type="button" size="sm" variant={openId === r.id ? "default" : "outline"} onClick={() => setOpenId(r.id)}>
                      Run {r.number}
                    </Button>
                    <span>{new Date(r.ran_at).toLocaleString()}</span>
                    <span className="text-muted-foreground">
                      by {r.ran_by_name}, {STRATEGIES.find((s) => s.value === r.strategy)?.label},{" "}
                      {r.counts.change} new prices, {RUN_STATUS[r.status] ?? r.status}
                    </span>
                  </li>
                ))}
              </ul>
            )}
          </CardContent>
        </Card>
      )}
      {openId && online && (
        <RunDetail
          key={`${openId}-${changed}`}
          runId={openId}
          currency={currency}
          permissions={permissions}
          membershipId={context.seller_membership_id}
          onChanged={refresh}
        />
      )}
    </section>
  );
}

function NewRun({ onDone }) {
  const [form, setForm] = useState({
    scope: "all",
    categories: [],
    strategy: "keep_profit",
    change: "",
    target: "",
    minMargin: "",
    maxIncrease: "",
    rounding: "0.10",
    mixSource: "",
  });
  const [categories, setCategories] = useState([]);
  const [rows, setRows] = useState(null);
  const [busy, setBusy] = useState(false);
  const [error, setError] = useState("");
  const set = (key) => (e) => setForm((f) => ({ ...f, [key]: e.target.value }));

  useEffect(() => {
    let cancelled = false;
    Promise.all([api.get("/api/v1/categories?page_size=200"), api.get("/api/v1/reports/payment-mix?days=30")]).then(
      ([cats, mix]) => {
        if (cancelled) return;
        setCategories(cats.results ?? cats);
        setRows(mixRows(mix));
        setForm((f) => ({ ...f, mixSource: `How customers paid from ${mix.from} to ${mix.to}` }));
      },
      (err) => !cancelled && setError(errorMessage(err)),
    );
    return () => {
      cancelled = true;
    };
  }, []);

  function toggleCategory(id, on) {
    setForm((f) => ({ ...f, categories: on ? [...f.categories, id] : f.categories.filter((c) => c !== id) }));
  }

  async function submit(event) {
    event.preventDefault();
    const { problem, body } = runBody(form, rows ?? []);
    if (problem) return setError(problem);
    setBusy(true);
    setError("");
    try {
      onDone(await api.post("/api/v1/price-runs", body));
    } catch (err) {
      setError(errorMessage(err));
    } finally {
      setBusy(false);
    }
  }

  const strategy = STRATEGIES.find((s) => s.value === form.strategy);
  return (
    <Card>
      <CardHeader>
        <CardTitle>Run the assistant</CardTitle>
        <CardDescription>Products without a cost price are listed and left out.</CardDescription>
      </CardHeader>
      <CardContent>
        <form onSubmit={submit} className="grid gap-4 text-sm">
          <fieldset className="grid gap-2">
            <legend className="font-medium">Which products</legend>
            <label className="flex items-center gap-2">
              <input type="radio" name="scope" value="all" checked={form.scope === "all"} onChange={set("scope")} />
              All products on sale
            </label>
            <label className="flex items-center gap-2">
              <input
                type="radio"
                name="scope"
                value="categories"
                checked={form.scope === "categories"}
                onChange={set("scope")}
              />
              Only these categories
            </label>
            {form.scope === "categories" && (
              <div className="flex flex-wrap gap-3 pl-6">
                {categories.length === 0 && <span className="text-muted-foreground">No categories yet.</span>}
                {categories.map((c) => (
                  <label key={c.id} className="flex items-center gap-1">
                    <input
                      type="checkbox"
                      checked={form.categories.includes(c.id)}
                      onChange={(e) => toggleCategory(c.id, e.target.checked)}
                    />
                    {c.name}
                  </label>
                ))}
              </div>
            )}
          </fieldset>
          <fieldset className="grid gap-2">
            <legend className="font-medium">How to set the prices</legend>
            {STRATEGIES.map((s) => (
              <label key={s.value} className="flex items-center gap-2">
                <input type="radio" name="strategy" value={s.value} checked={form.strategy === s.value} onChange={set("strategy")} />
                {s.label}
              </label>
            ))}
            <p className="text-muted-foreground">{strategy?.help}</p>
            {form.strategy === "change_percent" && (
              <Percent id="run-change" label="Change (%)" value={form.change} onChange={set("change")} />
            )}
            {form.strategy === "keep_margin" && (
              <Percent
                id="run-target"
                label="Target margin (%), empty keeps each item's own"
                value={form.target}
                onChange={set("target")}
              />
            )}
          </fieldset>
          <div className="flex flex-wrap items-end gap-3">
            <Percent id="run-min" label="Minimum margin after fees (%)" value={form.minMargin} onChange={set("minMargin")} />
            <Percent id="run-max" label="Largest increase (%)" value={form.maxIncrease} onChange={set("maxIncrease")} />
            <div className="grid gap-1">
              <Label htmlFor="run-rounding">Round up to the next</Label>
              <select id="run-rounding" className={selectClass} value={form.rounding} onChange={set("rounding")}>
                {ROUNDINGS.map((r) => (
                  <option key={r} value={r}>
                    {r}
                  </option>
                ))}
              </select>
            </div>
          </div>
          <fieldset className="grid gap-2">
            <legend className="font-medium">Payment mix</legend>
            <p className="text-muted-foreground">
              How customers paid over the last 30 days, with the fees you entered. Change the shares to try another mix.
            </p>
            {rows?.map((row, i) => (
              <div key={row.key} className="flex flex-wrap items-center gap-2">
                <Input
                  aria-label={`${row.label} share (%)`}
                  inputMode="decimal"
                  className="w-24"
                  value={row.share}
                  onChange={(e) => setRows((rs) => rs.map((r, j) => (j === i ? { ...r, share: e.target.value } : r)))}
                />
                <span>
                  % {row.label}
                  {!row.schedule && <span className="text-muted-foreground"> (no fee schedule: no fee counted)</span>}
                </span>
              </div>
            ))}
          </fieldset>
          <FormError>{error}</FormError>
          <Button type="submit" className="w-fit" disabled={busy || !rows}>
            {busy ? "Working it out…" : "Suggest prices"}
          </Button>
        </form>
      </CardContent>
    </Card>
  );
}

function Percent({ id, label, value, onChange }) {
  return (
    <div className="grid gap-1">
      <Label htmlFor={id}>{label}</Label>
      <Input id={id} inputMode="decimal" className="w-28" value={value} onChange={onChange} />
    </div>
  );
}

function RunDetail({ runId, currency, permissions, membershipId, onChanged }) {
  const [run, setRun] = useState(null);
  const [chosen, setChosen] = useState([]);
  const [note, setNote] = useState("");
  const [busy, setBusy] = useState(false);
  const [error, setError] = useState("");

  useEffect(() => {
    let cancelled = false;
    api.get(`/api/v1/price-runs/${runId}`).then(
      (found) => {
        if (cancelled) return;
        setRun(found);
        setChosen(changeIds(found));
      },
      (err) => !cancelled && setError(errorMessage(err)),
    );
    return () => {
      cancelled = true;
    };
  }, [runId]);

  async function act(action) {
    setError("");
    const body = {};
    if (action === "ask") {
      if (!chosen.length) return setError("Choose at least one new price.");
      if (!note.trim()) return setError("Say why the prices should change.");
      Object.assign(body, { line_ids: chosen, reason: note.trim() });
    }
    if (action === "decline") {
      if (!note.trim()) return setError("Say why you decline.");
      body.reason = note.trim();
    }
    if (action === "approve" && note.trim()) body.reason = note.trim();
    setBusy(true);
    try {
      const updated = await api.post(`/api/v1/price-runs/${runId}/${action}`, body);
      setRun(updated);
      setNote("");
      onChanged();
    } catch (err) {
      setError(errorMessage(err));
    } finally {
      setBusy(false);
    }
  }

  if (!run) return <FormError>{error}</FormError>;
  const actions = runActions(run, { permissions, membershipId });
  const picking = run.status === "ready" && actions.includes("ask");
  const money = (v) => (v == null ? "" : formatMoney(v, currency));
  return (
    <Card>
      <CardHeader>
        <CardTitle>
          Run {run.number}: {RUN_STATUS[run.status] ?? run.status}
        </CardTitle>
        <CardDescription>
          {STRATEGIES.find((s) => s.value === run.strategy)?.label}
          {run.change_percent != null && ` (${Number(run.change_percent)} %)`}, rounded up to the next {Number(run.rounding).toFixed(2)}
          {run.min_margin_percent != null && `, at least ${Number(run.min_margin_percent)} % margin`}
          {run.max_increase_percent != null && `, at most ${Number(run.max_increase_percent)} % more`}. Mix:{" "}
          {run.mix.map((m) => `${Number(m.share_percent)} % ${m.label || "unnamed"} (${m.fees})`).join(", ")}.{" "}
          {run.mix_source}
        </CardDescription>
      </CardHeader>
      <CardContent className="grid gap-3 text-sm">
        {run.reason && <p>Why: {run.reason}</p>}
        {run.decision_note && (
          <p>
            {run.status === "declined" ? "Declined" : "Approved"} by {run.decided_by_name}: {run.decision_note}
          </p>
        )}
        {run.status === "applied" && <p>{run.applied_count} new prices applied. Tills get them at their next sync.</p>}
        {run.status === "applied" && <StaleLabelsNotice check={run.applied_count} />}
        <DataTable
          label="Suggested prices"
          pageSize={50}
          columns={[
            picking && {
              id: "apply",
              header: "Apply",
              className: "w-px",
              cell: (line) =>
                line.status === "change" && (
                  <input
                    type="checkbox"
                    aria-label={`Apply ${line.name}`}
                    checked={chosen.includes(line.id)}
                    onChange={(e) =>
                      setChosen((c) => (e.target.checked ? [...c, line.id] : c.filter((x) => x !== line.id)))
                    }
                  />
                ),
            },
            {
              id: "product",
              header: "Product",
              className: "min-w-36",
              sortValue: (line) => line.name,
              cell: (line) => (
                <>
                  <span className="font-medium">{line.name}</span>
                  {line.status !== "change" && <span className="text-muted-foreground">, {LINE_STATUS[line.status]}</span>}
                  {!picking && line.selected && <span className="text-muted-foreground">, asked</span>}
                  <span className="block text-xs text-muted-foreground md:hidden">
                    Now {money(line.old_price)}, cost {money(line.cost)}, margin {marginText(line)}
                  </span>
                  <span className="block text-xs text-muted-foreground lg:hidden">{line.why.join(" ")}</span>
                  {line.apply_note && <span className="block text-xs text-warning lg:hidden">{line.apply_note}</span>}
                </>
              ),
            },
            { id: "now", header: "Now", numeric: true, hideBelow: "md", cell: (line) => money(line.old_price) },
            { id: "cost", header: "Cost", numeric: true, hideBelow: "md", cell: (line) => money(line.cost) },
            {
              id: "suggested",
              header: "Suggested",
              numeric: true,
              cell: (line) => <span className="font-medium">{line.status === "change" ? money(line.new_price) : ""}</span>,
            },
            { id: "margin", header: "Margin after fees", numeric: true, hideBelow: "md", cell: (line) => marginText(line) },
            {
              id: "why",
              header: "Why",
              hideBelow: "lg",
              cell: (line) => (
                <span className="text-muted-foreground">
                  {line.why.join(" ")}
                  {line.apply_note && <span className="block text-warning">{line.apply_note}</span>}
                </span>
              ),
            },
          ].filter(Boolean)}
          rows={run.lines}
          rowKey={(line) => line.id}
        />
        {actions.length > 0 && (
          <div className="grid gap-2">
            {(actions.includes("ask") || actions.includes("approve")) && (
              <div className="grid gap-1">
                <Label htmlFor={`run-note-${run.id}`}>
                  {actions.includes("ask") ? "Why the prices should change" : "Note (needed to decline)"}
                </Label>
                <Input id={`run-note-${run.id}`} value={note} maxLength={200} onChange={(e) => setNote(e.target.value)} />
              </div>
            )}
            <FormError>{error}</FormError>
            <div className="flex flex-wrap gap-2">
              {actions.includes("ask") && (
                <Button type="button" onClick={() => act("ask")} disabled={busy}>
                  Ask a manager to approve {chosen.length} new prices
                </Button>
              )}
              {actions.includes("approve") && (
                <Button type="button" onClick={() => act("approve")} disabled={busy}>
                  Approve and apply
                </Button>
              )}
              {actions.includes("decline") && (
                <Button type="button" variant="outline" onClick={() => act("decline")} disabled={busy}>
                  Decline
                </Button>
              )}
              {actions.includes("apply") && (
                <Button type="button" variant="outline" onClick={() => act("apply")} disabled={busy}>
                  Apply (approved on the Approvals page)
                </Button>
              )}
              {actions.includes("withdraw") && (
                <Button type="button" variant="ghost" onClick={() => act("withdraw")} disabled={busy}>
                  Take back the request
                </Button>
              )}
            </div>
          </div>
        )}
      </CardContent>
    </Card>
  );
}
