"use client";

import { Label } from "@/components/ui/label";

export const NEW_CATEGORY = "__new__";

const SELECT = "h-10 rounded-lg border bg-card pl-3 text-sm shadow-xs";

/**
 * Category picker for product forms. Lists active categories, plus the product's current
 * one if it has since been archived. `allowNew` adds "New category…".
 */
export function CategorySelect({ id, value, onChange, categories, allowNew = false, label = "Category" }) {
  const options = categories.filter((c) => c.is_active || c.id === value);
  return (
    <div className="grid gap-1.5">
      <Label htmlFor={id}>{label}</Label>
      <select id={id} value={value ?? ""} onChange={(e) => onChange(e.target.value || null)} className={SELECT}>
        <option value="">No category</option>
        {options.map((c) => (
          <option key={c.id} value={c.id}>
            {c.name}
            {c.is_active ? "" : " (archived)"}
          </option>
        ))}
        {allowNew && <option value={NEW_CATEGORY}>New category…</option>}
      </select>
    </div>
  );
}
