"use client";

import { ScanButton } from "@/components/scan-button";
import { Input } from "@/components/ui/input";
import { Label } from "@/components/ui/label";
import { addCode } from "@/lib/camera-scan";

/** Label + input + optional hint, wired together for screen readers. */
export function FormField({ id, label, hint, scan = false, ...inputProps }) {
  const hintId = hint ? `${id}-hint` : undefined;
  // `scan` adds a camera icon that appends the scanned code to the field, whether the field is
  // controlled or not.
  function addScanned(code) {
    const input = document.getElementById(id);
    if (!input) return;
    const setter = Object.getOwnPropertyDescriptor(HTMLInputElement.prototype, "value").set;
    setter.call(input, addCode(input.value, code));
    input.dispatchEvent(new Event("input", { bubbles: true }));
    input.focus();
  }
  return (
    <div className="grid gap-2">
      <Label htmlFor={id}>{label}</Label>
      {scan ? (
        <div className="relative">
          <Input id={id} name={id} aria-describedby={hintId} {...inputProps} className="pr-11" />
          <ScanButton onScan={addScanned} className="absolute right-1 top-1/2 -translate-y-1/2" />
        </div>
      ) : (
        <Input id={id} name={id} aria-describedby={hintId} {...inputProps} />
      )}
      {hint && (
        <p id={hintId} className="text-xs text-muted-foreground">
          {hint}
        </p>
      )}
    </div>
  );
}

/** Inline error announced to assistive technology. */
export function FormError({ children }) {
  if (!children) return null;
  return (
    <p role="alert" className="rounded-lg border border-destructive/25 bg-destructive/8 px-3 py-2 text-sm text-destructive">
      {children}
    </p>
  );
}
