"use client";

import { DetailScreenSkeleton, TableScreenSkeleton } from "@/components/skeleton-screens";
import { SkeletonTable } from "@/components/skeleton";
import Big from "big.js";
import { Eye } from "lucide-react";
import { useCallback, useEffect, useState } from "react";

import { Breadcrumbs } from "@/components/breadcrumbs";
import { DataTable } from "@/components/data-table";
import { FormError, FormField } from "@/components/form-field";
import { Button } from "@/components/ui/button";
import { Card, CardContent, CardDescription, CardHeader, CardTitle } from "@/components/ui/card";
import { Input } from "@/components/ui/input";
import { Label } from "@/components/ui/label";
import { formatMoney } from "@/domain/money";
import { PAYMENT_LABELS, PAYMENT_METHODS } from "@/domain/sale";
import { useSync } from "@/features/sync/sync-provider";
import { getCustomer, listCustomers, totalOwed, unreflectedEntries } from "@/offline/customers/customers";
import { api } from "@/services/api/client";

import { OwedAmount, owedText } from "./owed";

const SHORT_LABELS = { cash: "Cash", momo: "MoMo", card: "Card", bank_transfer: "Bank" };

/**
 * Customers and what they owe (step 3.3). Lists, adding customers and recording payments
 * work offline from this device's copy; the full statement and editing details need the
 * server.
 */
export function Customers() {
  const { till } = useSync();
  const [openId, setOpenId] = useState(null);
  const permissions = till.context?.permissions ?? [];
  if (!till.context) return <TableScreenSkeleton buttons={1} filters selects={1} />;
  if (openId) return <CustomerDetail id={openId} onBack={() => setOpenId(null)} permissions={permissions} />;
  return <CustomerList onOpen={setOpenId} permissions={permissions} />;
}

function CustomerList({ onOpen, permissions }) {
  const { repo, status, till, addCustomer } = useSync();
  const currency = till.context.currency;
  const [search, setSearch] = useState("");
  const [owing, setOwing] = useState(false);
  const [rows, setRows] = useState(null);
  const [all, setAll] = useState([]);
  const [changed, setChanged] = useState(0);
  const [adding, setAdding] = useState(false);
  const canCreate = permissions.includes("customers.customer.create");

  useEffect(() => {
    let cancelled = false;
    const timer = setTimeout(() => {
      Promise.all([listCustomers(repo, { search, owing }), listCustomers(repo, { active: false })]).then(([shown, every]) => {
        if (cancelled) return;
        setRows(shown);
        setAll(every);
      });
    }, 100);
    return () => {
      cancelled = true;
      clearTimeout(timer);
    };
  }, [repo, search, owing, status, changed]);

  const owingCount = all.filter((c) => new Big(c.owed).gt(0)).length;

  return (
    <section className="grid gap-4">
      <div className="flex flex-wrap items-end justify-between gap-2">
        <div>
          <h1 className="text-2xl font-semibold sm:text-[1.75rem]">Customers</h1>
          <p className="text-sm text-muted-foreground" data-testid="customers-total">
            {owingCount} owing, {formatMoney(totalOwed(all), currency)} in total
          </p>
        </div>
        {canCreate && !adding && <Button onClick={() => setAdding(true)}>Add customer</Button>}
      </div>

      {adding && (
        <AddCustomer
          currency={currency}
          onCancel={() => setAdding(false)}
          onSave={async (fields) => {
            const result = await addCustomer(fields);
            setAdding(false);
            setChanged((n) => n + 1);
            return result;
          }}
        />
      )}

      <div className="flex flex-wrap items-center gap-2">
        <Label htmlFor="customer-filter" className="sr-only">Search customers</Label>
        <Input id="customer-filter" className="max-w-xs" placeholder="Search name or phone"
          value={search} onChange={(e) => setSearch(e.target.value)} autoComplete="off" />
        <Button type="button" size="sm" variant={owing ? "default" : "outline"} aria-pressed={owing}
          onClick={() => setOwing((v) => !v)}>
          Owing only
        </Button>
      </div>

      {rows === null ? (
        <SkeletonTable rows={6} columns={4} />
      ) : (
        <DataTable
          label="Customers"
          pageSize={25}
          pageKey={`${search}|${owing}`}
          empty={search || owing ? "No customer matches." : "No customers yet. Add one here or at the till."}
          onRowClick={(c) => onOpen(c.id)}
          columns={[
            {
              id: "name",
              header: "Name",
              className: "w-full min-w-32 [overflow-wrap:anywhere]",
              sortValue: (c) => c.name,
              cell: (c) => (
                <>
                  <button type="button" onClick={() => onOpen(c.id)}
                    className="cursor-pointer text-left font-medium underline-offset-4 hover:underline">
                    {c.name}
                  </button>
                  {c.local && <span className="ml-2 text-xs text-muted-foreground">(not sent yet)</span>}
                  {c.phone && <span className="block text-muted-foreground sm:hidden">{c.phone}</span>}
                </>
              ),
            },
            { id: "phone", header: "Phone", hideBelow: "sm", className: "whitespace-nowrap", cell: (c) => c.phone },
            {
              id: "owed",
              header: "Balance",
              numeric: true,
              sortValue: (c) => Number(c.owed),
              cell: (c) => <OwedAmount owed={c.owed} currency={currency} />,
            },
          ]}
          rows={rows}
          rowKey={(c) => c.id}
          actions={(c) => [{ label: "Open", name: `Open ${c.name}`, icon: Eye, onClick: () => onOpen(c.id) }]}
        />
      )}
    </section>
  );
}

function AddCustomer({ onSave, onCancel, currency }) {
  const [name, setName] = useState("");
  const [phone, setPhone] = useState("");
  const [limit, setLimit] = useState("");
  const [error, setError] = useState("");
  const [busy, setBusy] = useState(false);

  async function submit(event) {
    event.preventDefault();
    setBusy(true);
    setError("");
    try {
      await onSave({ name, phone, creditLimit: limit });
    } catch (err) {
      setError(err.message || "The customer could not be saved.");
      setBusy(false);
    }
  }

  return (
    <Card>
      <CardHeader>
        <CardTitle>New customer</CardTitle>
        <CardDescription>Works offline. Two customers may share a phone number; a manager is told.</CardDescription>
      </CardHeader>
      <CardContent>
        <form onSubmit={submit} className="grid max-w-md gap-3">
          <FormField id="customer-name" label="Name" value={name} maxLength={120} required autoFocus
            onChange={(e) => setName(e.target.value)} />
          <FormField id="customer-phone" label="Phone (optional)" value={phone} inputMode="tel" maxLength={30}
            onChange={(e) => setPhone(e.target.value)} />
          <FormField id="customer-limit" label={`Credit limit, ${currency} (optional)`} value={limit}
            inputMode="decimal" hint="Only a warning at the till: selling past it is still allowed."
            onChange={(e) => setLimit(e.target.value)} />
          <FormError>{error}</FormError>
          <div className="flex gap-2">
            <Button type="submit" disabled={busy}>{busy ? "Saving…" : "Save customer"}</Button>
            <Button type="button" variant="ghost" onClick={onCancel}>Cancel</Button>
          </div>
        </form>
      </CardContent>
    </Card>
  );
}

function entryLabel(entry) {
  if (entry.kind === "credit_sale") return `Sale ${entry.receipt_no ?? ""} on credit`;
  if (entry.kind === "refund") return `Items returned, ${entry.receipt_no ?? ""}`;
  const method = PAYMENT_LABELS[entry.method] ?? entry.method;
  return `Payment, ${method}${entry.reference ? `, Ref ${entry.reference}` : ""}`;
}

function CustomerDetail({ id, onBack, permissions }) {
  const { repo, status, online, till, takePayment } = useSync();
  const currency = till.context.currency;
  const [customer, setCustomer] = useState(null);
  const [statement, setStatement] = useState(null); // {entries, entry_count} | {error}
  const [changed, setChanged] = useState(0);
  const [editing, setEditing] = useState(false);
  const canPay = permissions.includes("customers.payment.record");
  const canEdit = permissions.includes("customers.customer.edit");

  const reload = useCallback(() => setChanged((n) => n + 1), []);

  useEffect(() => {
    let cancelled = false;
    getCustomer(repo, id).then((row) => !cancelled && setCustomer(row ?? false));
    return () => {
      cancelled = true;
    };
  }, [repo, id, status, changed]);

  // The statement lives on the server; this device only has its own entries.
  const isLocal = customer?.local;
  const loaded = Boolean(customer);
  useEffect(() => {
    if (!online || isLocal || !loaded) return undefined;
    let cancelled = false;
    api.get(`/api/v1/customers/${id}/statement`).then(
      async (data) => {
        if (cancelled) return;
        // Also refreshes this device's copy of the customer (balance, details).
        await repo.put("customers", data.customer);
        setStatement({ entries: data.entries, entry_count: data.entry_count });
        const fresh = await getCustomer(repo, id);
        if (!cancelled) setCustomer(fresh);
      },
      (error) => !cancelled && setStatement({ error: error.message || "Could not load the statement." }),
    );
    return () => {
      cancelled = true;
    };
    // Refetched after this page records something and after each successful sync.
  }, [repo, id, online, isLocal, loaded, changed, status?.lastSuccessAt]);

  if (customer === null) return <DetailScreenSkeleton />;
  if (customer === false) {
    return (
      <section className="grid gap-2">
        <p>This customer is not on this device.</p>
        <Button variant="outline" onClick={onBack}>Back to customers</Button>
      </section>
    );
  }

  const unsent = unreflectedEntries(customer, customer.entries);
  const limitPassed = customer.credit_limit != null && new Big(customer.owed).gt(customer.credit_limit);

  return (
    <section className="grid gap-4">
      <Breadcrumbs items={[{ label: "Customers", onClick: onBack }, { label: customer.name }]} />
      <Card>
        <CardHeader>
          <CardTitle data-testid="customer-name">{customer.name}</CardTitle>
          <CardDescription>
            {customer.phone ?? "No phone"}
            {customer.credit_limit != null && `, Credit limit ${formatMoney(customer.credit_limit, currency)}`}
            {customer.is_active === false && ", Archived"}
            {customer.local && ", Not sent to the server yet"}
          </CardDescription>
        </CardHeader>
        <CardContent className="grid gap-2">
          <p className="text-2xl font-semibold" data-testid="customer-owes">{owedText(customer.owed, currency)}</p>
          {limitPassed && (
            <p className="text-sm text-warning">Over the credit limit.</p>
          )}
          {unsent.length > 0 && (
            <p className="text-xs text-muted-foreground">
              Includes {unsent.length} {unsent.length === 1 ? "entry" : "entries"} from this device not yet on the server.
            </p>
          )}
          {canEdit && !customer.local && !editing && (
            <div>
              <Button variant="outline" size="sm" disabled={!online} onClick={() => setEditing(true)}>
                Edit details
              </Button>
              {!online && <span className="ml-2 text-xs text-muted-foreground">Editing needs a connection.</span>}
            </div>
          )}
        </CardContent>
      </Card>

      {editing && (
        <EditCustomer customer={customer} currency={currency}
          onDone={async (saved) => {
            if (saved) await repo.put("customers", saved);
            setEditing(false);
            reload();
          }} />
      )}

      {canPay && (
        <RecordPayment customer={customer} currency={currency}
          onSave={async (fields) => {
            await takePayment({ customerId: customer.id, ...fields });
            reload();
          }} />
      )}

      <section className="grid gap-2" aria-labelledby="statement-heading">
        <h2 id="statement-heading" className="font-semibold">Statement</h2>
        {(unsent.length > 0 || statement?.entries?.length > 0) && (
          <Statement
            currency={currency}
            entries={[...unsent.map((entry) => ({ ...entry, note: "Not sent yet" })), ...(statement?.entries ?? [])]}
          />
        )}
        {!online && !customer.local && (
          <p className="text-xs text-muted-foreground">Offline: showing only entries from this device. The full statement loads when online.</p>
        )}
        {statement?.error && <FormError>{statement.error}</FormError>}
        {statement?.entries && statement.entry_count > statement.entries.length && (
          <p className="text-xs text-muted-foreground">
            Showing the latest {statement.entries.length} of {statement.entry_count} entries.
          </p>
        )}
        {unsent.length === 0 && (customer.local || statement?.entries?.length === 0) && (
          <p className="text-sm text-muted-foreground">Nothing yet.</p>
        )}
      </section>
    </section>
  );
}

function Statement({ entries, currency }) {
  const at = (entry) => entry.occurred_at ?? entry.created_at;
  const date = (entry) => new Date(at(entry)).toLocaleString();
  const after = (entry) => (entry.balance_after != null ? owedText(entry.balance_after, currency) : "");
  return (
    <DataTable
      label="Statement"
      pageSize={25}
      columns={[
        {
          id: "entry",
          header: "Entry",
          className: "w-full min-w-32 [overflow-wrap:anywhere]",
          cell: (entry) => (
            <>
              {entryLabel(entry)}
              <span className="block text-xs text-muted-foreground md:hidden">{date(entry)}</span>
              {entry.note && <span className="block text-xs text-muted-foreground">{entry.note}</span>}
            </>
          ),
        },
        { id: "date", header: "Date", hideBelow: "md", className: "whitespace-nowrap", sortValue: at, cell: date },
        {
          id: "amount",
          header: "Amount",
          numeric: true,
          sortValue: (entry) => Number(entry.amount),
          cell: (entry) => {
            const owes = new Big(entry.amount).gt(0);
            return (
              <>
                <span className={owes ? "font-medium" : "text-success"}>
                  {owes ? "+" : "−"}
                  {formatMoney(new Big(entry.amount).abs().toFixed(), currency)}
                </span>
                <span className="block text-xs font-normal text-muted-foreground sm:hidden">{after(entry)}</span>
              </>
            );
          },
        },
        {
          id: "after",
          header: "Balance after",
          numeric: true,
          hideBelow: "sm",
          cell: (entry) => <span className="text-muted-foreground">{after(entry)}</span>,
        },
      ]}
      rows={entries}
      rowKey={(entry) => entry.id}
    />
  );
}

function RecordPayment({ customer, currency, onSave }) {
  const [method, setMethod] = useState("cash");
  const [amount, setAmount] = useState("");
  const [reference, setReference] = useState("");
  const [error, setError] = useState("");
  const [done, setDone] = useState("");
  const [busy, setBusy] = useState(false);
  const owes = new Big(customer.owed).gt(0);

  async function submit(event) {
    event.preventDefault();
    setBusy(true);
    setError("");
    setDone("");
    try {
      await onSave({ method, amount, reference });
      setDone(`Payment of ${formatMoney(amount, currency)} recorded.`);
      setAmount("");
      setReference("");
    } catch (err) {
      setError(err.message || "The payment could not be saved.");
    } finally {
      setBusy(false);
    }
  }

  return (
    <Card>
      <CardHeader>
        <CardTitle>Record a payment</CardTitle>
        <CardDescription>Works offline. Paying more than owed is allowed: the extra is kept as credit.</CardDescription>
      </CardHeader>
      <CardContent>
        <form onSubmit={submit} className="grid max-w-md gap-3">
          <div className="grid grid-cols-4 gap-1" role="group" aria-label="Payment method">
            {PAYMENT_METHODS.map((m) => (
              <Button key={m} type="button" size="sm" variant={method === m ? "default" : "outline"}
                aria-pressed={method === m} aria-label={PAYMENT_LABELS[m]}
                onClick={() => setMethod(m)}>
                {SHORT_LABELS[m]}
              </Button>
            ))}
          </div>
          <Label htmlFor="payment-amount">Amount</Label>
          <div className="flex gap-2">
            <Input id="payment-amount" inputMode="decimal" autoComplete="off" value={amount}
              onChange={(e) => setAmount(e.target.value)} />
            {owes && (
              <Button type="button" variant="secondary" size="sm" className="h-9"
                onClick={() => setAmount(new Big(customer.owed).toFixed(2))}>
                All owed
              </Button>
            )}
          </div>
          {method !== "cash" && (
            <>
              <FormField id="payment-reference" label="Reference (optional)" value={reference} maxLength={100}
                placeholder="e.g. transaction ID" onChange={(e) => setReference(e.target.value)} />
              <p className="text-xs text-warning">
                Recorded, not verified. Check the payment arrived before saving.
              </p>
            </>
          )}
          <FormError>{error}</FormError>
          {done && <p role="status" className="text-sm text-success">{done}</p>}
          <div>
            <Button type="submit" disabled={busy || !amount.trim()}>{busy ? "Saving…" : "Record payment"}</Button>
          </div>
        </form>
      </CardContent>
    </Card>
  );
}

function EditCustomer({ customer, currency, onDone }) {
  const [name, setName] = useState(customer.name);
  const [phone, setPhone] = useState(customer.phone ?? "");
  const [limit, setLimit] = useState(customer.credit_limit ?? "");
  const [active, setActive] = useState(customer.is_active !== false);
  const [error, setError] = useState("");
  const [busy, setBusy] = useState(false);

  async function submit(event) {
    event.preventDefault();
    setBusy(true);
    setError("");
    try {
      const saved = await api.patch(`/api/v1/customers/${customer.id}`, {
        details_version: customer.details_version,
        name,
        phone: phone.trim() || null,
        credit_limit: String(limit).trim() || null,
        is_active: active,
      });
      await onDone(saved);
    } catch (err) {
      setError(
        err.code === "stale_customer"
          ? "Someone else changed this customer meanwhile. Close this form to see their changes, then try again."
          : err.message || "The changes could not be saved.",
      );
      setBusy(false);
    }
  }

  return (
    <Card>
      <CardHeader>
        <CardTitle>Edit details</CardTitle>
        <CardDescription>Needs a connection. What the customer owes cannot be edited here.</CardDescription>
      </CardHeader>
      <CardContent>
        <form onSubmit={submit} className="grid max-w-md gap-3">
          <FormField id="edit-name" label="Name" value={name} maxLength={120} required
            onChange={(e) => setName(e.target.value)} />
          <FormField id="edit-phone" label="Phone (optional)" value={phone} inputMode="tel" maxLength={30}
            onChange={(e) => setPhone(e.target.value)} />
          <FormField id="edit-limit" label={`Credit limit, ${currency} (optional)`} value={limit} inputMode="decimal"
            onChange={(e) => setLimit(e.target.value)} />
          <label className="flex items-center gap-2 text-sm">
            <input type="checkbox" checked={!active} onChange={(e) => setActive(!e.target.checked)} />
            Archived (hidden from the till; what they owe is kept)
          </label>
          <FormError>{error}</FormError>
          <div className="flex gap-2">
            <Button type="submit" disabled={busy}>{busy ? "Saving…" : "Save"}</Button>
            <Button type="button" variant="ghost" onClick={() => onDone(null)}>Cancel</Button>
          </div>
        </form>
      </CardContent>
    </Card>
  );
}
