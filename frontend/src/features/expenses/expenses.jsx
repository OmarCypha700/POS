"use client";

import { FormTableScreenSkeleton } from "@/components/skeleton-screens";
import { useCallback, useEffect, useState } from "react";

import { DataTable } from "@/components/data-table";
import { FormError, FormField } from "@/components/form-field";
import { Button } from "@/components/ui/button";
import { Card, CardContent, CardDescription, CardHeader, CardTitle } from "@/components/ui/card";
import { Input } from "@/components/ui/input";
import { Label } from "@/components/ui/label";
import { formatMoney } from "@/domain/money";
import { isRecordedMethod, PAYMENT_LABELS, PAYMENT_METHODS } from "@/domain/sale";
import { Categories } from "@/features/products/categories";
import { useSync } from "@/features/sync/sync-provider";
import { errorMessage } from "@/lib/errors";
import {
  activeExpenseCategories,
  expensesBetween,
  expenseTotals,
} from "@/offline/expenses/expenses";
import { businessDate, dayBounds } from "@/domain/time";
import { api } from "@/services/api/client";

const SHORT_LABELS = { cash: "Cash", momo: "MoMo", card: "Card", bank_transfer: "Bank" };
const SYNC_NOTE = { pending: "Not sent yet", needs_attention: "Not accepted: see Needs attention" };

/**
 * Money paid out (step 3.4). Recording works offline; today's list for this device comes
 * from the device. Managers also see the whole business for today (online) and manage the
 * categories.
 */
export function Expenses() {
  const { till, status, online } = useSync();
  const [changed, setChanged] = useState(0);
  const [allCategories, setAllCategories] = useState(null);
  const permissions = till.context?.permissions ?? [];
  const canRecord = permissions.includes("expenses.expense.record");
  const canView = permissions.includes("expenses.expense.view");
  const canManage = permissions.includes("expenses.category.manage");
  const refresh = useCallback(() => setChanged((n) => n + 1), []);

  // Category management lists archived ones too, so it reads from the server.
  useEffect(() => {
    if (!canManage || !online) return undefined;
    let cancelled = false;
    api.get("/api/v1/expense-categories?page_size=200").then(
      (data) => !cancelled && setAllCategories(data.results),
      () => !cancelled && setAllCategories(null),
    );
    return () => {
      cancelled = true;
    };
  }, [canManage, online, changed]);

  if (!till.context) return <FormTableScreenSkeleton />;
  const currency = till.context.currency;

  return (
    <section className="grid gap-4">
      <div>
        <h1 className="text-2xl font-semibold sm:text-[1.75rem]">Expenses</h1>
        <p className="text-sm text-muted-foreground">
          Money paid out of the business. Expenses cannot be changed once saved.
        </p>
      </div>
      {canRecord && <RecordExpense currency={currency} onSaved={refresh} />}
      <DeviceToday currency={currency} changed={changed} status={status} />
      {canView && online && <BusinessToday currency={currency} changed={changed} status={status} />}
      {canManage && online && allCategories && (
        <Categories
          categories={allCategories}
          onChanged={refresh}
          endpoint="/api/v1/expense-categories"
          title="Expense categories"
          description="Shown when recording an expense, in this order. Devices get changes at their next sync."
          placeholder="e.g. Fuel"
        />
      )}
    </section>
  );
}

function RecordExpense({ currency, onSaved }) {
  const { repo, status, addExpense } = useSync();
  const [categories, setCategories] = useState([]);
  const [amount, setAmount] = useState("");
  const [categoryId, setCategoryId] = useState(null);
  const [method, setMethod] = useState("cash");
  const [reference, setReference] = useState("");
  const [note, setNote] = useState("");
  const [error, setError] = useState("");
  const [done, setDone] = useState("");
  const [busy, setBusy] = useState(false);

  useEffect(() => {
    let cancelled = false;
    activeExpenseCategories(repo).then((rows) => !cancelled && setCategories(rows));
    return () => {
      cancelled = true;
    };
  }, [repo, status?.catalogueSyncedAt]);
  // A category archived since it was chosen falls back to none.
  const chosen = categories.some((c) => c.id === categoryId) ? categoryId : null;

  async function submit(event) {
    event.preventDefault();
    setBusy(true);
    setError("");
    setDone("");
    try {
      const saved = await addExpense({ amount, method, categoryId: chosen, note, reference });
      setDone(
        `Saved: ${formatMoney(saved.amount, currency)}${saved.category_name ? ` for ${saved.category_name}` : ""}.`,
      );
      setAmount("");
      setNote("");
      setReference("");
      onSaved();
    } catch (err) {
      setError(err.message || "The expense could not be saved.");
    } finally {
      setBusy(false);
    }
  }

  return (
    <Card>
      <CardHeader>
        <CardTitle>Record an expense</CardTitle>
        <CardDescription>Works offline. Cash paid out lowers the cash expected in the drawer.</CardDescription>
      </CardHeader>
      <CardContent>
        <form onSubmit={submit} className="grid max-w-lg gap-3">
          <FormField id="expense-amount" label={`Amount, ${currency}`} value={amount} inputMode="decimal"
            autoComplete="off" required autoFocus onChange={(e) => setAmount(e.target.value)} />
          <div className="grid gap-1.5">
            <span className="text-sm font-medium" id="expense-category-label">Category</span>
            <div className="flex flex-wrap gap-1" role="group" aria-labelledby="expense-category-label">
              {[{ id: null, name: "None" }, ...categories].map((c) => (
                <Button key={c.id ?? "none"} type="button" size="sm"
                  variant={chosen === c.id ? "default" : "outline"} aria-pressed={chosen === c.id}
                  onClick={() => setCategoryId(c.id)}>
                  {c.name}
                </Button>
              ))}
            </div>
          </div>
          <div className="grid gap-1.5">
            <span className="text-sm font-medium" id="expense-method-label">Paid with</span>
            <div className="grid grid-cols-4 gap-1" role="group" aria-labelledby="expense-method-label">
              {PAYMENT_METHODS.map((m) => (
                <Button key={m} type="button" size="sm" variant={method === m ? "default" : "outline"}
                  aria-pressed={method === m} aria-label={PAYMENT_LABELS[m]} onClick={() => setMethod(m)}>
                  {SHORT_LABELS[m]}
                </Button>
              ))}
            </div>
          </div>
          {method !== "cash" && (
            <>
              <FormField id="expense-reference" label="Reference (optional)" value={reference} maxLength={100}
                placeholder="e.g. transaction ID" autoComplete="off" onChange={(e) => setReference(e.target.value)} />
              <p className="text-xs text-warning">Recorded, not verified.</p>
            </>
          )}
          <div className="grid gap-1.5">
            <Label htmlFor="expense-note">
              Note <span className="font-normal text-muted-foreground">(optional)</span>
            </Label>
            <Input id="expense-note" value={note} maxLength={200} autoComplete="off"
              placeholder="e.g. Trotro to the market" onChange={(e) => setNote(e.target.value)} />
          </div>
          <FormError>{error}</FormError>
          {done && <p role="status" className="text-sm text-success">{done}</p>}
          <div>
            <Button type="submit" disabled={busy || !amount.trim()}>{busy ? "Saving…" : "Save expense"}</Button>
          </div>
        </form>
      </CardContent>
    </Card>
  );
}

function Totals({ totals, currency, testId }) {
  return (
    <div className="grid gap-0.5 text-sm" data-testid={testId}>
      <p className="flex justify-between text-base font-semibold">
        <span>{totals.count} {totals.count === 1 ? "expense" : "expenses"}</span>
        <span>{formatMoney(totals.total, currency)}</span>
      </p>
      {Object.entries(totals.by_method).map(([method, amount]) => (
        <p key={method} className="flex justify-between text-muted-foreground">
          <span>{PAYMENT_LABELS[method] ?? method}{isRecordedMethod(method) && "*"}</span>
          <span>{formatMoney(amount, currency)}</span>
        </p>
      ))}
      {Object.keys(totals.by_method).some(isRecordedMethod) && (
        <p className="text-xs text-muted-foreground">* Recorded, not verified.</p>
      )}
    </div>
  );
}

function ExpenseTable({ label, rows, currency, note }) {
  const at = (e) => e.created_at ?? e.occurred_at;
  const time = (e) => new Date(at(e)).toLocaleTimeString([], { hour: "2-digit", minute: "2-digit" });
  const paid = (e) => `${PAYMENT_LABELS[e.method] ?? e.method}${e.reference ? `, Ref ${e.reference}` : ""}`;
  const category = (e) => e.category_name ?? "No category";
  return (
    <DataTable
      label={label}
      pageSize={25}
      columns={[
        {
          id: "what",
          header: "Spent on",
          className: "w-full min-w-32 [overflow-wrap:anywhere]",
          sortValue: category,
          cell: (e) => (
            <>
              <span className="font-medium">{category(e)}</span>
              {e.note && <span className="block text-muted-foreground">{e.note}</span>}
              <span className="block text-xs text-muted-foreground md:hidden">
                {time(e)}, {paid(e)}
              </span>
              {note?.(e) && <span className="block text-xs text-muted-foreground">{note(e)}</span>}
            </>
          ),
        },
        { id: "time", header: "Time", hideBelow: "md", sortValue: at, cell: time },
        { id: "paid", header: "Paid with", hideBelow: "md", sortValue: paid, cell: paid },
        { id: "by", header: "By", hideBelow: "lg", cell: (e) => e.recorded_by ?? "" },
        {
          id: "amount",
          header: "Amount",
          numeric: true,
          sortValue: (e) => Number(e.amount),
          cell: (e) => <span className="font-medium">{formatMoney(e.amount, currency)}</span>,
        },
      ]}
      rows={rows}
      rowKey={(e) => e.id}
    />
  );
}

function DeviceToday({ currency, changed, status }) {
  const { repo, till } = useSync();
  const timeZone = till.context.timezone;
  const [rows, setRows] = useState(null);

  useEffect(() => {
    let cancelled = false;
    const { from, to } = dayBounds(businessDate(new Date(), timeZone), timeZone);
    expensesBetween(repo, from, to).then((found) => !cancelled && setRows(found));
    return () => {
      cancelled = true;
    };
  }, [repo, changed, status, timeZone]);

  if (rows === null) return null;
  return (
    <section className="grid gap-2" aria-labelledby="device-today-heading">
      <h2 id="device-today-heading" className="font-semibold">Today on this device</h2>
      {rows.length === 0 ? (
        <p className="text-sm text-muted-foreground">No expenses recorded here today.</p>
      ) : (
        <>
          <Totals totals={expenseTotals(rows, currency)} currency={currency} testId="device-today-totals" />
          <ExpenseTable label="Today's expenses on this device" rows={rows} currency={currency}
            note={(e) => SYNC_NOTE[e.sync_status]} />
        </>
      )}
    </section>
  );
}

function BusinessToday({ currency, changed, status }) {
  const { till } = useSync();
  const timeZone = till.context.timezone;
  const [data, setData] = useState(null);

  useEffect(() => {
    let cancelled = false;
    const { from, to } = dayBounds(businessDate(new Date(), timeZone), timeZone);
    const query = `from=${encodeURIComponent(from)}&to=${encodeURIComponent(to)}`;
    Promise.all([
      api.get(`/api/v1/expenses/totals?${query}`),
      api.get(`/api/v1/expenses?${query}&page_size=200`),
    ]).then(
      ([totals, list]) => !cancelled && setData({ totals, rows: list.results }),
      (error) => !cancelled && setData({ error: errorMessage(error) }),
    );
    return () => {
      cancelled = true;
    };
  }, [changed, status?.lastSuccessAt, timeZone]);

  if (data === null) return null;
  return (
    <section className="grid gap-2" aria-labelledby="business-today-heading">
      <h2 id="business-today-heading" className="font-semibold">Today, all devices (on the server)</h2>
      {data.error ? (
        <FormError>{data.error}</FormError>
      ) : data.rows.length === 0 ? (
        <p className="text-sm text-muted-foreground">Nothing has reached the server today yet.</p>
      ) : (
        <>
          <Totals totals={data.totals} currency={currency} testId="business-today-totals" />
          <ExpenseTable label="Today's expenses on the server" rows={data.rows} currency={currency} />
        </>
      )}
    </section>
  );
}
