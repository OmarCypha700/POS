"use client";

import { useEffect, useState } from "react";

import { FormError } from "@/components/form-field";
import { Button } from "@/components/ui/button";
import { Input } from "@/components/ui/input";
import { Label } from "@/components/ui/label";
import { useSync } from "@/features/sync/sync-provider";
import { listCustomers } from "@/offline/customers/customers";

import { OwedAmount } from "./owed";

const SHOWN = 6;

/**
 * Name a customer on the sale (step 3.3): search those on this device, or add a new one,
 * offline included. Needed for anything put on credit.
 */
export function CustomerPicker({ customer, onChange, currency, canCreate }) {
  const { repo, status, addCustomer } = useSync();
  const [open, setOpen] = useState(false);
  const [search, setSearch] = useState("");
  const [found, setFound] = useState([]);
  const [adding, setAdding] = useState(false);
  const [name, setName] = useState("");
  const [phone, setPhone] = useState("");
  const [error, setError] = useState("");
  const [duplicates, setDuplicates] = useState([]);

  useEffect(() => {
    if (!open) return undefined;
    let cancelled = false;
    const timer = setTimeout(() => {
      listCustomers(repo, { search }).then((rows) => !cancelled && setFound(rows.slice(0, SHOWN)));
    }, 100);
    return () => {
      cancelled = true;
      clearTimeout(timer);
    };
  }, [repo, open, search, status?.catalogueSyncedAt]);

  function choose(chosen, dupes = []) {
    onChange(chosen);
    setDuplicates(dupes);
    setOpen(false);
    setAdding(false);
    setSearch("");
    setName("");
    setPhone("");
    setError("");
  }

  async function create(event) {
    event.preventDefault();
    setError("");
    try {
      const { customer: created, duplicates: dupes } = await addCustomer({ name, phone });
      choose({ ...created, owed: "0" }, dupes);
    } catch (err) {
      setError(err.message || "The customer could not be saved.");
    }
  }

  if (customer) {
    return (
      <div className="grid gap-1 rounded-xl bg-muted/60 p-2.5 text-sm" data-testid="sale-customer">
        <div className="flex items-center justify-between gap-2">
          <span>
            <span className="text-muted-foreground">Customer </span>
            <span className="font-medium">{customer.name}</span>
          </span>
          <Button type="button" size="sm" variant="ghost" onClick={() => choose(null)}>
            Remove
          </Button>
        </div>
        <OwedAmount owed={customer.owed} currency={currency} />
        {duplicates.length > 0 && (
          <p className="text-xs text-warning">
            Another customer has this phone number ({duplicates.map((d) => d.name).join(", ")}). Saved
            anyway; a manager will be asked to check.
          </p>
        )}
      </div>
    );
  }

  if (!open) {
    return (
      <Button type="button" variant="outline" size="sm" className="till-short:h-7" onClick={() => setOpen(true)}>
        Add customer to sale
      </Button>
    );
  }

  return (
    <div className="grid gap-2 rounded-xl bg-muted/60 p-2.5 text-sm">
      {!adding ? (
        <>
          <Label htmlFor="customer-search">Customer</Label>
          <Input
            id="customer-search"
            value={search}
            onChange={(e) => setSearch(e.target.value)}
            placeholder="Name or phone"
            autoComplete="off"
            autoFocus
          />
          <ul className="grid gap-1" aria-label="Matching customers">
            {found.map((c) => (
              <li key={c.id}>
                <button
                  type="button"
                  onClick={() => choose(c)}
                  className="flex w-full justify-between gap-2 rounded-lg bg-card px-3 py-2 text-left transition-colors hover:bg-accent"
                >
                  <span>
                    {c.name}
                    {c.phone && <span className="text-muted-foreground">, {c.phone}</span>}
                  </span>
                  <OwedAmount owed={c.owed} currency={currency} compact />
                </button>
              </li>
            ))}
          </ul>
          {found.length === 0 && <p className="text-muted-foreground">No customer matches.</p>}
          <div className="flex gap-2">
            {canCreate && (
              <Button type="button" size="sm" variant="secondary"
                onClick={() => { setAdding(true); setName(/\d/.test(search) ? "" : search); setPhone(/\d/.test(search) ? search : ""); }}>
                New customer
              </Button>
            )}
            <Button type="button" size="sm" variant="ghost" onClick={() => setOpen(false)}>
              Cancel
            </Button>
          </div>
        </>
      ) : (
        // Not a <form>: this sits inside the sale form.
        <div className="grid gap-2" role="group" aria-label="New customer">
          <Label htmlFor="new-customer-name">Name</Label>
          <Input id="new-customer-name" value={name} maxLength={120} autoFocus
            onChange={(e) => setName(e.target.value)}
            onKeyDown={(e) => e.key === "Enter" && create(e)} />
          <Label htmlFor="new-customer-phone">
            Phone <span className="font-normal text-muted-foreground">(optional)</span>
          </Label>
          <Input id="new-customer-phone" value={phone} inputMode="tel" maxLength={30}
            onChange={(e) => setPhone(e.target.value)}
            onKeyDown={(e) => e.key === "Enter" && create(e)} />
          <FormError>{error}</FormError>
          <div className="flex gap-2">
            <Button type="button" size="sm" onClick={create}>
              Save customer
            </Button>
            <Button type="button" size="sm" variant="ghost" onClick={() => setAdding(false)}>
              Back
            </Button>
          </div>
        </div>
      )}
    </div>
  );
}
