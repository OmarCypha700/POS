"use client";

import { useState } from "react";

import { Button } from "@/components/ui/button";
import { Input } from "@/components/ui/input";

import { parseDiscount } from "./cart";

/**
 * Small form for a discount, on a line or on the whole sale (step 4.3): a percentage or an
 * amount. `onApply(discount|null)`; null removes it.
 */
export function DiscountEditor({ id, label, current, currency, onApply, onCancel }) {
  const [type, setType] = useState(current?.type ?? "percent");
  const [value, setValue] = useState(current?.value ?? "");
  const [error, setError] = useState("");

  function apply(event) {
    event.preventDefault();
    event.stopPropagation();
    const parsed = parseDiscount(type, value, currency);
    if (parsed?.error) {
      setError(parsed.error);
      return;
    }
    onApply(parsed);
  }

  return (
    <div className="grid gap-2 rounded-md bg-muted/50 p-2" role="group" aria-label={label}>
      <div className="flex flex-wrap items-center gap-1">
        {[
          ["percent", "%"],
          ["amount", currency],
        ].map(([kind, text]) => (
          <Button key={kind} type="button" size="sm" variant={type === kind ? "default" : "outline"}
            aria-pressed={type === kind} onClick={() => setType(kind)}>
            {text}
          </Button>
        ))}
        <label htmlFor={id} className="sr-only">{label}</label>
        <Input id={id} className="h-8 w-24 pointer-coarse:h-11" inputMode="decimal" value={value} autoFocus autoComplete="off"
          onChange={(e) => {
            setValue(e.target.value);
            setError("");
          }}
          onKeyDown={(e) => e.key === "Enter" && apply(e)} />
        <Button type="button" size="sm" onClick={apply}>Apply</Button>
        {current && (
          <Button type="button" size="sm" variant="ghost" onClick={() => onApply(null)}>Remove</Button>
        )}
        <Button type="button" size="sm" variant="ghost" onClick={onCancel}>Cancel</Button>
      </div>
      {error && <p className="text-xs text-destructive" role="alert">{error}</p>}
    </div>
  );
}
