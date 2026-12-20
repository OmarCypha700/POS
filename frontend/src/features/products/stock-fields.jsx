import { Label } from "@/components/ui/label";
import { useBatchesOn } from "@/features/stock/batches-on";

import { unitOptions } from "./variant-logic";

/**
 * "Count stock for this item" and the unit it is sold in (doc 27 §5.7), for the add and edit
 * forms. `wasCounted` is what the saved product says, so changing it can be explained first.
 */
export function StockFields({ idPrefix, counted, onCountedChange, unit, wasCounted, wasBatched }) {
  const batches = useBatchesOn();
  const noteId = `${idPrefix}-count-note`;
  let note = "Turn off for services and food made to order: selling it raises no stock warning.";
  if (wasCounted === true && !counted) {
    note = "Its stock records stay. Sales stop counting it until you turn this back on.";
  } else if (wasCounted === false && counted) {
    note = "Count its stock after saving: sales made while it was off were not taken away.";
  }
  return (
    <>
      <div className="grid gap-1.5">
        <Label htmlFor={`${idPrefix}-unit`}>Unit</Label>
        <select
          id={`${idPrefix}-unit`}
          name="unit"
          defaultValue={unit ?? "each"}
          className="h-10 rounded-lg border bg-card pl-3 text-sm shadow-xs"
        >
          {unitOptions(unit).map((option) => (
            <option key={option} value={option}>
              {option}
            </option>
          ))}
        </select>
      </div>
      <div className="grid content-start gap-1 text-sm">
        <label className="flex items-center gap-2">
          <input type="checkbox" name="track_stock" checked={counted} aria-describedby={noteId}
            onChange={(e) => onCountedChange(e.target.checked)} />
          Count stock for this item
        </label>
        <p id={noteId} role="status" className="text-xs text-muted-foreground">
          {note}
        </p>
        {batches && counted && (
          <label className="mt-1 flex items-center gap-2">
            <input type="checkbox" name="track_batches" defaultChecked={wasBatched} />
            Record batch numbers and expiry dates
          </label>
        )}
      </div>
    </>
  );
}
