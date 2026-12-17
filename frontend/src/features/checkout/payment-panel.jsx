"use client";

import Big from "big.js";

import { Button } from "@/components/ui/button";
import { MoneyInput } from "@/components/money-input";
import { Input } from "@/components/ui/input";
import { Label } from "@/components/ui/label";
import { formatMoney } from "@/domain/money";
import { PAYMENT_LABELS, PAYMENT_METHODS } from "@/domain/sale";

import { suggestedCash } from "./cart";
import { changeMethod, removePayment, updatePayment } from "./payments";

/** The ways of paying that happen outside the till and are recorded by hand. At the till
 * they are one button, "Digital"; which one it was is a small choice under it. */
export const ONLINE_METHODS = ["momo", "card", "bank_transfer"];
const ONLINE_LABELS = { momo: "Mobile money", card: "Card", bank_transfer: "Bank transfer" };
const selectClass = "h-10 w-full rounded-lg border bg-card pl-3 text-sm shadow-xs till-short:h-8";

const REFERENCE_HINT = {
  momo: "Check the MoMo confirmation message before completing.",
  card: "Check the card machine shows the payment approved.",
  bank_transfer: "Check the transfer has arrived before completing.",
};

/**
 * How the customer pays (step 3.1). Two buttons, Cash and Digital (plus Credit for
 * staff allowed to sell on credit, step 3.3). With a payment account connected, Digital
 * goes straight to the provider's flow (`provider`: available, open, locked, onOpen, onClose;
 * `providerSlot` is that flow). Without one, or offline, the cashier RECORDS a mobile money,
 * card or bank payment after checking it outside the app: nothing here verifies those.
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
  provider = null,
  providerSlot = null,
}) {
  const single = payments.filter((p) => !p.payment_attempt_id).length === 1 && payments.length === 1;
  const nothingDue = new Big(total).lte(0);
  const { allocation, due } = summary;
  const takesCredit = methods.includes("credit");
  // The provider flow takes the first row that is still to be paid.
  const providerRowKey = payments.find((p) => !p.payment_attempt_id)?.key;
  const locked = Boolean(provider?.locked);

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
              className={`grid gap-1 ${takesCredit ? "grid-cols-3" : "grid-cols-2"}`}
              role="group"
              aria-label={`${label} method`}
            >
              {[
                ["cash", "Cash", "Cash"],
                ["online", "Digital", "Digital payment"],
                ...(takesCredit ? [["credit", "Credit", "Credit"]] : []),
              ].map(([kind, text, name]) => {
                const pressed = kind === "online" ? ONLINE_METHODS.includes(row.method) : row.method === kind;
                return (
                  <Button
                    key={kind}
                    type="button"
                    size="sm"
                    variant={pressed ? "default" : "outline"}
                    className="h-auto min-h-8 px-2 leading-tight whitespace-normal pointer-coarse:min-h-11 till-short:min-h-7"
                    aria-pressed={pressed}
                    aria-label={name}
                    disabled={locked}
                    onClick={() => {
                      if (kind !== "online") {
                        provider?.onClose();
                        onChange(changeMethod(payments, row.key, kind, total, currency));
                      } else if (provider?.available && row.key === providerRowKey) {
                        // Straight to the provider: nothing typed by hand on this row stays.
                        onChange(updatePayment(payments, row.key, { method: "momo", amount: "", reference: "" }));
                        provider.onOpen();
                      } else {
                        onChange(changeMethod(payments, row.key, ONLINE_METHODS.includes(row.method) ? row.method : "momo", total, currency));
                      }
                    }}
                  >
                    {text}
                  </Button>
                );
              })}
            </div>
            {provider?.open && row.key === providerRowKey ? (
              <>
                {providerSlot}
                {!locked && (
                  <Button type="button" size="sm" variant="ghost" className="justify-self-start"
                    onClick={() => {
                      provider.onClose();
                      onChange(changeMethod(payments, row.key, "momo", total, currency));
                    }}>
                    Record it by hand instead
                  </Button>
                )}
              </>
            ) : (
              <>
            {ONLINE_METHODS.includes(row.method) && (
              <div className="grid gap-1">
                <Label htmlFor={`pay-kind-${row.key}`}>Paid by</Label>
                <select
                  id={`pay-kind-${row.key}`}
                  className={selectClass}
                  value={row.method}
                  onChange={(e) => onChange(changeMethod(payments, row.key, e.target.value, total, currency))}
                >
                  {ONLINE_METHODS.filter((m) => methods.includes(m)).map((m) => (
                    <option key={m} value={m}>{ONLINE_LABELS[m]}</option>
                  ))}
                </select>
              </div>
            )}
            {provider?.available && ONLINE_METHODS.includes(row.method) && row.key === providerRowKey && (
              <Button type="button" size="sm" variant="outline" className="justify-self-start"
                onClick={() => {
                  onChange(updatePayment(payments, row.key, { amount: "", reference: "" }));
                  provider.onOpen();
                }}>
                Ask the customer to pay through {provider.name}
              </Button>
            )}
            <Label htmlFor={amountId}>
              {row.method === "cash"
                ? "Cash received"
                : row.method === "credit"
                  ? "Amount on credit"
                  : `${PAYMENT_LABELS[row.method]} amount`}
            </Label>
            <MoneyInput
              id={amountId}
              className="till-short:h-8"
              value={row.amount}
              onValueChange={(amount) => onChange(updatePayment(payments, row.key, { amount }))}
            />
            {row.method === "cash" && single && (
              <div className="flex flex-wrap gap-1">
                <Button type="button" size="sm" variant="secondary" className="px-2 text-xs pointer-coarse:h-11 till-short:h-7" disabled={nothingDue}
                  onClick={() => onChange(updatePayment(payments, row.key, { amount: total }))}>
                  Exact
                </Button>
                {suggestedCash(total, currency).map((amount) => (
                  <Button key={amount} type="button" size="sm" variant="secondary" className="px-2 text-xs pointer-coarse:h-11 till-short:h-7"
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
