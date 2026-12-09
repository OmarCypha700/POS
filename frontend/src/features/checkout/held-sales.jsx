"use client";

import { useEffect, useState } from "react";

import { Button } from "@/components/ui/button";
import { formatMoney } from "@/domain/money";
import { useSync } from "@/features/sync/sync-provider";
import { discardHeld, heldSales } from "@/offline/sales/held";

const time = (iso) => new Date(iso).toLocaleTimeString([], { hour: "2-digit", minute: "2-digit" });

/**
 * Sales parked on this till (step 4.3, D8). "Continue" brings one back when the current sale
 * is empty; "Remove" throws one away.
 */
export function HeldSales({ version, cartEmpty, excludeId = null, onContinue, onClose }) {
  const { repo, till } = useSync();
  const { register_id: registerId, currency } = till.context;
  const [rows, setRows] = useState(null);
  const [reload, setReload] = useState(0);

  useEffect(() => {
    let cancelled = false;
    heldSales(repo, registerId).then(
      (found) => !cancelled && setRows(found.filter((h) => h.id !== excludeId)),
    );
    return () => {
      cancelled = true;
    };
  }, [repo, registerId, version, reload, excludeId]);

  async function remove(held) {
    if (!window.confirm(`Remove the held sale of ${formatMoney(held.total, currency)}? It cannot be brought back.`)) return;
    await discardHeld(repo, held.id);
    setReload((n) => n + 1);
  }

  return (
    <section aria-labelledby="held-heading" className="grid gap-2 rounded-xl bg-muted/60 p-3 text-sm">
      <div className="flex items-center justify-between">
        <h2 id="held-heading" className="font-semibold">Held sales</h2>
        <Button type="button" size="sm" variant="ghost" onClick={onClose}>Close</Button>
      </div>
      {rows?.length === 0 && <p className="text-muted-foreground">No held sales on this till.</p>}
      {!cartEmpty && rows?.length > 0 && (
        <p className="text-muted-foreground">Finish or hold the current sale to continue one of these.</p>
      )}
      <ul className="grid gap-2" aria-label="Held sales">
        {rows?.map((held) => (
          <li key={held.id} className="flex flex-wrap items-center justify-between gap-2 border-b pb-2">
            <span>
              <span className="font-medium">{formatMoney(held.total, currency)}</span>
              {", "}{held.count} {held.count === 1 ? "item" : "items"}, held {time(held.held_at)}
              {held.customer && `, ${held.customer.name}`}
              {held.held_by && `, by ${held.held_by}`}
            </span>
            <span className="flex gap-1">
              <Button type="button" size="sm" disabled={!cartEmpty} onClick={() => onContinue(held)}>Continue</Button>
              <Button type="button" size="sm" variant="outline" onClick={() => remove(held)}>Remove</Button>
            </span>
          </li>
        ))}
      </ul>
      <p className="text-xs text-muted-foreground">
        Held sales stay on this till only and are removed when the shift closes.
      </p>
    </section>
  );
}

/** How many sales are held on this till (not counting one being finished now). */
export function useHeldCount(version, excludeId = null) {
  const { repo, till } = useSync();
  const registerId = till.context?.register_id;
  const [count, setCount] = useState(0);
  useEffect(() => {
    if (!registerId) return undefined;
    let cancelled = false;
    heldSales(repo, registerId).then(
      (rows) => !cancelled && setCount(rows.filter((h) => h.id !== excludeId).length),
    );
    return () => {
      cancelled = true;
    };
  }, [repo, registerId, version, excludeId]);
  return count;
}
