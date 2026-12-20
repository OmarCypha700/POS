"use client";

import { useEffect, useState } from "react";

import { Label } from "@/components/ui/label";
import { formatQuantity } from "@/features/checkout/cart";
import { api } from "@/services/api/client";

import { expiryText } from "./batch-logic";

/** The value that stands for stock in no batch; "" means nothing is chosen yet. */
export const NO_BATCH = "none";

export const batchValue = (value) => (value === NO_BATCH ? null : value);

/**
 * Which batch of a product, at one branch (doc 30). With `earliestFirst` the batch expiring
 * soonest is chosen once the list arrives; otherwise the person has to choose.
 */
export function BatchSelect({ id, variant, branch, value, onChange, earliestFirst = false }) {
  const [rows, setRows] = useState(null);
  useEffect(() => {
    let cancelled = false;
    api.get(`/api/v1/stock-batches?page_size=200&variant=${variant}&branch=${branch}`).then(
      (page) => {
        if (cancelled) return;
        setRows(page.results);
        // Never an expired one by default: sending that on has to be chosen.
        if (earliestFirst) {
          const good = page.results.find((r) => r.days_left >= 0);
          onChange(good?.batch ?? (page.results.length ? "" : NO_BATCH));
        }
      },
      () => !cancelled && setRows([]),
    );
    return () => {
      cancelled = true;
    };
    // onChange is a new function on every render; the list depends only on these two.
    // eslint-disable-next-line react-hooks/exhaustive-deps
  }, [variant, branch]);

  return (
    <div className="grid gap-1.5">
      <Label htmlFor={id}>Batch</Label>
      <select id={id} value={value ?? ""} required onChange={(e) => onChange(e.target.value)}
        className="h-10 rounded-lg border bg-card pl-3 text-sm shadow-xs">
        <option value="" disabled>{rows === null ? "Loading…" : "Choose a batch"}</option>
        {(rows ?? []).map((r) => (
          <option key={r.batch} value={r.batch}>
            {r.batch_number}, expires {expiryText(r.expiry_date)} ({formatQuantity(r.on_hand)}){r.days_left < 0 ? " (expired)" : ""}
          </option>
        ))}
        <option value={NO_BATCH}>No batch</option>
      </select>
    </div>
  );
}
