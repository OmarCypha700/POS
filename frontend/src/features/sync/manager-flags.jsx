"use client";

import { SkeletonList } from "@/components/skeleton";
import { useCallback, useEffect, useState } from "react";

import { FormError } from "@/components/form-field";
import { Button } from "@/components/ui/button";
import { errorMessage } from "@/lib/errors";
import { api } from "@/services/api/client";

import { permissionFlagMessage } from "./permission-flag";
import { useSync } from "./sync-provider";

/** What each conflict type means, for a shop manager (doc 06 §7). */
const EXPLAIN = {
  negative_stock: (d) =>
    `${d.product ?? "A product"} went below zero (${d.on_hand}). Count it and adjust the stock.`,
  // Doc 30: batches and expiry.
  expired_batch_sold: (d) =>
    `${d.product ?? "A product"} was sold from batch ${d.batch}, which expired on ${d.expiry_date}.`,
  batch_short: (d) =>
    `More of ${d.product ?? "a product"} was sold from batch ${d.batch} than was on record. Count the batch.`,
  batch_unknown: (d) =>
    `The till named a batch of ${d.product ?? "a product"} that is not on record. The earliest one was used.`,
  price_mismatch: (d) =>
    `${d.product ?? "A product"} was sold at ${d.sold_at_price}; the price then was ${d.expected_price ?? "unknown"}.`,
  totals_mismatch: (d) => `The till's total (${d.device_total}) differed from the server's (${d.server_total}). The server's figure was kept.`,
  payment_short: (d) => `The amount received (${d.tendered}) was less than the total (${d.total}).`,
  non_cash_overpaid: (d) =>
    `Mobile money, card or bank payments (${d.non_cash}) were more than the total (${d.total}). The difference can't be given as change; check what the customer paid.`,
  // Step 3.3: customers and credit.
  possible_duplicate_customer: (d) =>
    `${d.name ?? "A new customer"} has the same phone number as ${(d.same_phone ?? []).map((o) => o.name).join(", ") || "another customer"}. Check whether they are the same person.`,
  credit_limit_exceeded: (d) =>
    `${d.customer ?? "A customer"} now owes ${d.balance}, over their credit limit of ${d.credit_limit}. The sale was kept.`,
  payment_unverified: (d) =>
    `A sale said ${d.amount} was paid through the payment provider, but the server could not confirm it: ${d.reason} The sale was kept and the payment counted as recorded, not confirmed.`,
  // Step 6.4: a refund the till asked to send back through the provider could not be.
  provider_refund_problem: (d) =>
    `${d.receipt_no ?? "A void or return"} asked to send ${d.amount} back through the payment provider, but it could not be: ${d.reason}`,
  credit_not_allowed: (d) =>
    `${d.amount} was sold on credit by someone not allowed to give credit. The sale and the debt were kept.`,
  customer_overpaid: (d) =>
    `${d.customer ?? "A customer"} paid ${d.paid} but owed ${d.owed}. ${d.held_for_customer} is held as credit for them.`,
  archived_customer_used: (d) => `${d.customer ?? "An archived customer"} was used on a sale although archived.`,
  unknown_customer: () => "A sale named a customer the server does not know. The sale was kept without the customer.",
  plan_limit_exceeded: (d) =>
    `The plan allows ${d.allowed} ${d.limit === "limits.customers" ? "customers" : "of these"}; one more was added offline and kept.`,
  unknown_expense_category: () =>
    "An expense named a category the server does not know. It was kept without a category.",
  // Step 4.1: till shifts.
  shift_overlap: (d) =>
    `A second shift was opened on till ${d.register ?? ""} while another was still open. Both were kept; close the old one.`,
  cash_difference: (d) =>
    `Till ${d.register ?? ""} closed with ${d.counted} counted against ${d.expected} expected: ${String(d.difference).startsWith("-") ? `${String(d.difference).slice(1)} short` : `${d.difference} over`}.`,
  shift_total_mismatch: (d) =>
    `The till expected ${d.till_expected} in the drawer; the server worked out ${d.server_expected}. The server's figure was kept; something recorded on the till may not have arrived.`,
  unknown_shift: () => "Something was recorded against a shift the server does not know. It was kept without the shift.",
  shift_already_closed: () =>
    "Cash was recorded against a shift that was already closed. It was kept; check the shift's count.",
  permission_changed: (d) => permissionFlagMessage(d),
  // Step 9.3: held while the business moved, and refused when it was applied.
  held_event_rejected: (d) =>
    `Something a till sent while the business was being moved (${d.event_type}) could not be added: ${d.error_detail ?? d.error_code}. Enter it again if it happened.`,
  register_mismatch: () => "Sold on a till assigned to a different register.",
  clock_skew: () => "The till's clock was well off when this sale was made.",
  seller_unverified: () =>
    "The till said someone else made this sale, but that person had not signed in on that till. It was credited to the person who sent it; check with your staff.",
};

/**
 * Sales the server accepted but flagged for a manager (negative stock, price differences…).
 * Shown to people with sync.conflict.view; closing needs sync.conflict.resolve.
 */
export function ManagerFlags() {
  const { till, online } = useSync();
  const permissions = till.context?.permissions ?? [];
  const canResolve = permissions.includes("sync.conflict.resolve");
  const [state, setState] = useState({ loading: true });
  const [version, setVersion] = useState(0);
  const reload = useCallback(() => setVersion((v) => v + 1), []);

  useEffect(() => {
    if (!online) return undefined;
    let cancelled = false;
    api.get("/api/v1/conflicts?status=open&page_size=100").then(
      (page) => !cancelled && setState({ loading: false, items: page.results }),
      (error) => !cancelled && setState({ loading: false, error: errorMessage(error) }),
    );
    return () => {
      cancelled = true;
    };
  }, [online, version]);

  if (!permissions.includes("sync.conflict.view")) return null;

  return (
    <section className="grid gap-3" aria-labelledby="flags-heading">
      <h2 id="flags-heading" className="text-lg font-semibold">
        Flags for managers
      </h2>
      <p className="text-sm text-muted-foreground">
        Sales that were kept but broke a rule. Fix the cause (for example, count the stock), then
        mark the flag resolved.
      </p>
      {!online && <p className="text-sm text-muted-foreground">Needs an internet connection.</p>}
      {online && state.loading && <SkeletonList rows={2} />}
      {state.error && <FormError>{state.error}</FormError>}
      {state.items?.length === 0 && (
        <p className="rounded-xl border border-dashed border-input bg-card/60 px-4 py-10 text-center text-sm text-muted-foreground">No open flags.</p>
      )}
      <ul className="grid gap-2">
        {state.items?.map((item) => (
          <Flag key={item.id} item={item} canResolve={canResolve} onClosed={reload} />
        ))}
      </ul>
    </section>
  );
}

function Flag({ item, canResolve, onClosed }) {
  const [error, setError] = useState("");
  const [busy, setBusy] = useState(false);
  const explain = EXPLAIN[item.type] ?? (() => "Needs a look.");

  async function close(status) {
    setBusy(true);
    setError("");
    try {
      await api.post(`/api/v1/conflicts/${item.id}/close`, { status });
      onClosed();
    } catch (err) {
      setError(errorMessage(err));
      setBusy(false);
    }
  }

  return (
    <li className="grid gap-2 rounded-xl border bg-card shadow-card p-3 text-sm" data-testid="manager-flag">
      <div className="flex flex-wrap items-center gap-2">
        <span className="font-medium">{item.type.replace(/_/g, " ")}</span>
        <span className="rounded bg-muted px-1.5 py-0.5 text-xs">{item.severity}</span>
        <span className="ml-auto text-xs text-muted-foreground">
          {new Date(item.created_at).toLocaleString()}
        </span>
      </div>
      <p>{explain(item.details)}</p>
      {canResolve && (
        <div className="flex gap-2">
          <Button size="sm" disabled={busy} onClick={() => close("resolved")}>
            Mark resolved
          </Button>
          <Button size="sm" variant="outline" disabled={busy} onClick={() => close("dismissed")}>
            Dismiss
          </Button>
        </div>
      )}
      <FormError>{error}</FormError>
    </li>
  );
}
