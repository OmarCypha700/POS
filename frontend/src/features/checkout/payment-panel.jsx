"use client";

import Big from "big.js";

import { Button } from "@/components/ui/button";
import { Input } from "@/components/ui/input";
import { Label } from "@/components/ui/label";
import { formatMoney } from "@/domain/money";
import { PAYMENT_LABELS, PAYMENT_METHODS } from "@/domain/sale";

import { suggestedCash } from "./cart";
import { changeMethod, removePayment, updatePayment } from "./payments";

const SHORT_LABELS = { cash: "Cash", momo: "MoMo", card: "Card", bank_transfer: "Bank", credit: "Credit" };

const REFERENCE_HINT = {
  momo: "Check the MoMo confirmation message before completing.",
  card: "Check the card machine shows the payment approved.",
  bank_transfer: "Check the transfer has arrived before completing.",
};

/**
 * How the customer pays (step 3.1). Cash, or MoMo / card / bank transfer that the cashier
 * RECORDS after checking it outside the app: nothing here verifies those payments.
 * `methods` adds "credit" for staff allowed to sell on credit (step 3.3).
 */
export function PaymentPanel({
  payments,
  onChange,
  total,
  currency,
  summary,
  disabled,
  methods = PAYMENT_METHODS,
  confirmedBy = "the provider",
}) {
  const single = payments.filter((p) => !p.payment_attempt_id).length === 1 && payments.length === 1;
  const nothingDue = new Big(total).lte(0);
  const { allocation, due } = summary;

  return (
    <fieldset className="grid gap-3 till-short:gap-1.5" disabled={disabled}>
      <legend className="sr-only">Payment</legend>
      {payments.map((row, index) => {
        const amountId = `pay-amount-${row.key}`;
        const refId = `pay-ref-${row.key}`;
        const label = single ? "Payment" : `Payment ${index + 1}`;
        if (row.payment_attempt_id) {
          // Step 6.3: confirmed by the provider to the server. Locked: it is exactly what was paid.
          return (
            <div key={row.key} className="grid gap-1 rounded-lg bg-success/10 p-2.5" data-testid="payment-row">
              <p className="flex justify-between text-sm font-medium">
                <span>
                  {label}: {PAYMENT_LABELS[row.method]}, confirmed by {confirmedBy}
                </span>
                <span>{formatMoney(row.amount, currency)}</span>
              </p>
              <p className="text-xs text-muted-foreground">Reference {row.reference}</p>
            </div>
          );
        }
        return (
          <div key={row.key} className="grid gap-2 rounded-lg bg-muted/60 p-2.5 till-short:gap-1 till-short:p-2" data-testid="payment-row">
            {/* One way of paying needs no heading: the method buttons say it. */}
            {!single && (
              <div className="flex items-center justify-between">
                <span className="text-sm font-medium">{label}</span>
                <Button type="button" size="sm" variant="ghost"
                  onClick={() => onChange(removePayment(payments, row.key))}>
                  Remove
                </Button>
              </div>
            )}
            <div
              className="grid gap-1"
              style={{ gridTemplateColumns: `repeat(${methods.length}, minmax(0, 1fr))` }}
              role="group"
              aria-label={`${label} method`}
            >
              {methods.map((method) => (
                <Button
                  key={method}
                  type="button"
                  size="sm"
                  variant={row.method === method ? "default" : "outline"}
                  className="till-short:h-7"
                  aria-pressed={row.method === method}
                  aria-label={PAYMENT_LABELS[method]}
                  onClick={() => onChange(changeMethod(payments, row.key, method, total, currency))}
                >
                  {SHORT_LABELS[method]}
                </Button>
              ))}
            </div>
            <Label htmlFor={amountId}>
              {row.method === "cash"
                ? "Cash received"
                : row.method === "credit"
                  ? "Amount on credit"
                  : `${PAYMENT_LABELS[row.method]} amount`}
            </Label>
            <Input
              id={amountId}
              className="till-short:h-8"
              inputMode="decimal"
              autoComplete="off"
              value={row.amount}
              onChange={(e) => onChange(updatePayment(payments, row.key, { amount: e.target.value }))}
            />
            {row.method === "cash" && single && (
              <div className="flex flex-wrap gap-1">
                <Button type="button" size="sm" variant="secondary" className="px-2 text-xs till-short:h-7" disabled={nothingDue}
                  onClick={() => onChange(updatePayment(payments, row.key, { amount: total }))}>
                  Exact
                </Button>
                {suggestedCash(total, currency).map((amount) => (
                  <Button key={amount} type="button" size="sm" variant="secondary" className="px-2 text-xs till-short:h-7"
                    onClick={() => onChange(updatePayment(payments, row.key, { amount }))}>
                    {formatMoney(amount, currency)}
                  </Button>
                ))}
              </div>
            )}
            {row.method === "credit" && (
              <p className="text-xs text-muted-foreground">Added to what the customer owes.</p>
            )}
            {row.method !== "cash" && row.method !== "credit" && (
              <>
                <Label htmlFor={refId}>
                  Reference <span className="font-normal text-muted-foreground">(optional)</span>
                </Label>
                <Input
                  id={refId}
                  autoComplete="off"
                  maxLength={100}
                  placeholder="e.g. transaction ID"
                  value={row.reference}
                  onChange={(e) => onChange(updatePayment(payments, row.key, { reference: e.target.value }))}
                />
                <p className="text-xs text-warning">
                  Recorded, not verified. {REFERENCE_HINT[row.method]}
                </p>
              </>
            )}
          </div>
        );
      })}
      {/* Change due stays in view when a full sale panel scrolls this part. */}
      {summary.entries.length > 0 && !summary.problem && (
        <div className="grid gap-1 text-sm till:sticky till:bottom-0 till:bg-card">
          {!single && (
            <p className="flex justify-between">
              <span>Paid</span>
              <span>{formatMoney(allocation.tendered, currency)}</span>
            </p>
          )}
          <p className="flex justify-between text-base">
            <span>{allocation.paid_in_full ? "Change" : "Still to pay"}</span>
            <span data-testid="cart-change" className="font-semibold">
              {formatMoney(allocation.paid_in_full ? allocation.change : due, currency)}
            </span>
          </p>
        </div>
      )}
    </fieldset>
  );
}
