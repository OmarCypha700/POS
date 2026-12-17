"use client";

import { CardsScreenSkeleton } from "@/components/skeleton-screens";
import Link from "next/link";
import { useEffect, useState } from "react";

import { FormError } from "@/components/form-field";
import { Button } from "@/components/ui/button";
import { Card, CardContent, CardDescription, CardHeader, CardTitle } from "@/components/ui/card";
import { Input } from "@/components/ui/input";
import { Label } from "@/components/ui/label";
import { useSync } from "@/features/sync/sync-provider";
import { errorMessage } from "@/lib/errors";
import { approvalsApi } from "@/services/api/approvals";

import { approvalErrorText } from "./approval-flow";
import { minutesText, ruleChanges, ruleSentence, splitMinutes, toMinutes, UNITS } from "./approval-rules-logic";

// Step 6.7: prices from the pricing assistant always need approval (D6-9).
const ALWAYS_ASKED = "pricing.price_change";
const APPROVER_PERMISSION_NAMES = {
  "inventory.stocktake": "Approve large stocktake differences",
  "pricing.price_change": "Approve prices suggested by the pricing assistant",
};

const selectClass = "h-10 rounded-lg border bg-card pl-3 text-sm shadow-xs";

/**
 * Approval rules (step 5.2): when refunds, voids, discounts and stocktakes need approval,
 * whether a manager may approve on a till without internet, how long a request waits and an
 * approval stays usable, and who approves (a permission on roles, D-P3). Changes are audited
 * with before and after, and tills pick them up at their next sync.
 */
export function ApprovalRules() {
  const { till, online } = useSync();
  const permissions = till.context?.permissions ?? [];
  const manages = permissions.includes("approvals.policy.manage");
  const seesRoles = permissions.includes("access_control.role.view");
  const [rules, setRules] = useState(null);
  const [error, setError] = useState("");

  useEffect(() => {
    if (!online) return undefined;
    let cancelled = false;
    approvalsApi.policies().then(
      (rows) => !cancelled && setRules(rows),
      (err) => !cancelled && setError(errorMessage(err)),
    );
    return () => {
      cancelled = true;
    };
  }, [online]);

  if (!till.context) return <CardsScreenSkeleton cards={2} />;
  if (!online) {
    return (
      <section className="grid gap-2">
        <h1 className="text-2xl font-semibold sm:text-[1.75rem]">Approval rules</h1>
        <p className="text-sm text-muted-foreground">Connect to the server to see and change the rules.</p>
      </section>
    );
  }
  if (error) return <FormError>{error}</FormError>;
  if (!rules) return <CardsScreenSkeleton cards={2} />;

  const replace = (saved) => setRules((rows) => rows.map((r) => (r.action === saved.action ? saved : r)));
  return (
    <section className="grid gap-4">
      <div>
        <h1 className="text-2xl font-semibold sm:text-[1.75rem]">Approval rules</h1>
        <p className="text-sm text-muted-foreground">
          When someone must ask a manager first. People who may approve never need to ask. The tills learn a change the
          next time they sync, so it applies without internet too. Every change is kept in the audit log.
        </p>
      </div>
      {rules.map((rule) => (
        <RuleCard
          key={rule.action}
          rule={rule}
          currency={till.context.currency}
          manages={manages}
          seesRoles={seesRoles}
          onSaved={replace}
        />
      ))}
      {rules.find((r) => r.action === "sales.discount")?.is_active && <DiscountLimits manages={manages} />}
    </section>
  );
}

function formOf(rule) {
  return {
    is_active: rule.is_active,
    threshold: rule.threshold_amount === null ? undefined : String(Number(rule.threshold_amount)),
    percent: rule.has_percent ? (rule.threshold_percent == null ? "" : String(Number(rule.threshold_percent))) : undefined,
    grace: rule.has_grace ? String(rule.grace_minutes ?? 0) : undefined,
    allow_offline: rule.allow_offline,
    pending: splitMinutes(rule.pending_minutes),
    approved: splitMinutes(rule.approved_minutes),
  };
}

function RuleCard({ rule, currency, manages, seesRoles, onSaved }) {
  const [form, setForm] = useState(() => formOf(rule));
  const [error, setError] = useState("");
  const [done, setDone] = useState("");
  const [busy, setBusy] = useState(false);
  const id = rule.action.replace(".", "-");
  const set = (key) => (value) => setForm((f) => ({ ...f, [key]: value }));

  async function save(event) {
    event.preventDefault();
    setError("");
    setDone("");
    const pending = toMinutes(form.pending.value, form.pending.unit);
    const approved = toMinutes(form.approved.value, form.approved.unit);
    const problem = pending.error || approved.error;
    if (problem) return setError(`Waiting times: ${problem}`);
    const changes = ruleChanges(rule, {
      ...form,
      pending_minutes: pending.minutes,
      approved_minutes: approved.minutes,
    });
    if (Object.keys(changes).length === 0) return setDone("Nothing to save.");
    setBusy(true);
    try {
      const saved = await approvalsApi.updatePolicy(rule.action, changes);
      onSaved(saved);
      setForm(formOf(saved));
      setDone("Saved. Tills use it from their next sync.");
    } catch (err) {
      setError(approvalErrorText(err));
    } finally {
      setBusy(false);
    }
  }

  return (
    <Card>
      <CardHeader>
        <CardTitle>{rule.label}</CardTitle>
        <CardDescription>{ruleSentence(rule, currency)}</CardDescription>
      </CardHeader>
      <CardContent>
        <form onSubmit={save} className="grid gap-3 text-sm">
          <fieldset disabled={!manages} className="grid gap-3">
            {rule.action === ALWAYS_ASKED ? (
              <p className="font-medium">Always needs approval, never by the person who ran the assistant.</p>
            ) : (
              <label className="flex items-center gap-2 font-medium">
                <input type="checkbox" checked={form.is_active} onChange={(e) => set("is_active")(e.target.checked)} />
                {rule.label} need approval
              </label>
            )}
            {form.is_active && (
              <>
                {form.threshold !== undefined && (
                  <div className="flex flex-wrap items-end gap-3">
                    <div className="grid gap-1">
                      <Label htmlFor={`${id}-threshold`}>
                        {rule.has_percent ? `Worth more than (${currency} at cost)` : `Above (${currency}; 0 = every time)`}
                      </Label>
                      <Input
                        id={`${id}-threshold`}
                        inputMode="decimal"
                        className="w-32"
                        value={form.threshold}
                        onChange={(e) => set("threshold")(e.target.value)}
                      />
                    </div>
                    {rule.has_percent && (
                      <div className="grid gap-1">
                        <Label htmlFor={`${id}-percent`}>Or more than (% of counted items differ)</Label>
                        <Input
                          id={`${id}-percent`}
                          inputMode="decimal"
                          className="w-24"
                          value={form.percent}
                          onChange={(e) => set("percent")(e.target.value)}
                        />
                      </div>
                    )}
                    {rule.has_grace && (
                      <div className="grid gap-1">
                        <Label htmlFor={`${id}-grace`}>Except own sale within (minutes)</Label>
                        <Input
                          id={`${id}-grace`}
                          inputMode="numeric"
                          className="w-24"
                          value={form.grace}
                          onChange={(e) => set("grace")(e.target.value.replace(/\D/g, ""))}
                        />
                      </div>
                    )}
                  </div>
                )}
                {rule.offline_possible ? (
                  <label className="flex items-center gap-2">
                    <input
                      type="checkbox"
                      checked={form.allow_offline}
                      onChange={(e) => set("allow_offline")(e.target.checked)}
                    />
                    A manager set up on the till may approve there without internet
                  </label>
                ) : (
                  <p className="text-muted-foreground">Approved online only, by a manager from their own device.</p>
                )}
                <div className="flex flex-wrap gap-4">
                  <Wait
                    id={`${id}-pending`}
                    label="A request waits for a decision for"
                    value={form.pending}
                    fallback={rule.pending_minutes_default}
                    onChange={set("pending")}
                  />
                  <Wait
                    id={`${id}-approved`}
                    label="An approval can be used for"
                    value={form.approved}
                    fallback={rule.approved_minutes_default}
                    onChange={set("approved")}
                  />
                </div>
              </>
            )}
          </fieldset>
          <p>
            <span className="font-medium">Who approves: </span>
            {rule.approver_roles.join(", ")}.{" "}
            {seesRoles ? (
              <>
                Change it in{" "}
                <Link href="/roles/" className="underline underline-offset-4">
                  Roles
                </Link>{" "}
                (the permission &quot;{APPROVER_PERMISSION_NAMES[rule.action] ?? "Approve or decline other staff's requests"}&quot;).
              </>
            ) : null}
          </p>
          <FormError>{error}</FormError>
          {done && (
            <p role="status" className="text-success">
              {done}
            </p>
          )}
          {manages && (
            <Button type="submit" variant="outline" className="w-fit" disabled={busy}>
              {busy ? "Saving…" : `Save ${rule.label.toLowerCase()}`}
            </Button>
          )}
        </form>
      </CardContent>
    </Card>
  );
}

function Wait({ id, label, value, fallback, onChange }) {
  return (
    <div className="grid gap-1">
      <Label htmlFor={id}>{label}</Label>
      <div className="flex gap-2">
        <Input
          id={id}
          inputMode="numeric"
          className="w-20"
          value={value.value}
          onChange={(e) => onChange({ ...value, value: e.target.value.replace(/\D/g, "") })}
        />
        <select
          aria-label={`${label} (unit)`}
          className={selectClass}
          value={value.unit}
          onChange={(e) => onChange({ ...value, unit: e.target.value })}
        >
          {UNITS.map(([unit]) => (
            <option key={unit} value={unit}>
              {unit}
            </option>
          ))}
        </select>
      </div>
      <span className="text-xs text-muted-foreground">Usual: {minutesText(fallback)}</span>
    </div>
  );
}

/** How much discount each role may give without asking (step 4.3, D5). */
function DiscountLimits({ manages }) {
  const [rows, setRows] = useState(null);
  const [error, setError] = useState("");
  const [done, setDone] = useState("");

  useEffect(() => {
    let cancelled = false;
    approvalsApi.discountLimits().then(
      (found) => !cancelled && setRows(found),
      (err) => !cancelled && setError(errorMessage(err)),
    );
    return () => {
      cancelled = true;
    };
  }, []);

  async function save(row, text) {
    setError("");
    setDone("");
    const value = text.trim() === "" ? null : text.trim().replace(/%$/, "");
    try {
      const saved = await approvalsApi.setDiscountLimit(row.role_id, value);
      setRows((all) => all.map((r) => (r.role_id === saved.role_id ? saved : r)));
      setDone(`${saved.role_name}: saved.`);
    } catch (err) {
      setError(approvalErrorText(err));
    }
  }

  return (
    <Card>
      <CardHeader>
        <CardTitle>Discount each role may give without asking</CardTitle>
        <CardDescription>
          Above it, someone whose own limit covers the discount approves it. Empty means no limit. You cannot give a role
          more than you may give yourself.
        </CardDescription>
      </CardHeader>
      <CardContent className="grid gap-2 text-sm">
        <FormError>{error}</FormError>
        <ul className="grid gap-2" aria-label="Discount limits">
          {rows?.map((row) => (
            <LimitRow key={row.role_id} row={row} manages={manages} onSave={(text) => save(row, text)} />
          ))}
        </ul>
        {done && (
          <p role="status" className="text-success">
            {done}
          </p>
        )}
      </CardContent>
    </Card>
  );
}

function LimitRow({ row, manages, onSave }) {
  const [text, setText] = useState(row.max_percent === null ? "" : String(Number(row.max_percent)));
  const id = `limit-${row.role_id}`;
  return (
    <li>
      <form
        className="flex flex-wrap items-center gap-2"
        onSubmit={(e) => {
          e.preventDefault();
          onSave(text);
        }}
      >
        <Label htmlFor={id} className="w-40">
          {row.role_name}
        </Label>
        <Input
          id={id}
          inputMode="decimal"
          className="w-24"
          value={text}
          placeholder="No limit"
          disabled={!manages}
          onChange={(e) => setText(e.target.value)}
        />
        <span>%</span>
        {manages && (
          <Button type="submit" size="sm" variant="outline">
            Save
          </Button>
        )}
      </form>
    </li>
  );
}

/** Settings card: a way to the Approval rules page. */
export function ApprovalRulesCard() {
  return (
    <Card>
      <CardHeader>
        <CardTitle>Approval rules</CardTitle>
        <CardDescription>When refunds, voids, discounts and stocktakes need a manager, and who approves.</CardDescription>
      </CardHeader>
      <CardContent>
        <Link href="/approval-rules/" className="text-sm font-medium underline underline-offset-4">
          Open Approval rules
        </Link>
      </CardContent>
    </Card>
  );
}
