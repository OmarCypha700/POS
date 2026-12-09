import { Input } from "@/components/ui/input";
import { Label } from "@/components/ui/label";

/** Label + input + optional hint, wired together for screen readers. */
export function FormField({ id, label, hint, ...inputProps }) {
  const hintId = hint ? `${id}-hint` : undefined;
  return (
    <div className="grid gap-2">
      <Label htmlFor={id}>{label}</Label>
      <Input id={id} name={id} aria-describedby={hintId} {...inputProps} />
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
