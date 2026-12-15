/**
 * Does this sale have to wait for a shift? A cash sale taken with no shift open is in no
 * drawer count, so a shortage could not be caught. The owner can turn the rule off
 * (require_shift_for_cash); it only applies while the business uses shifts, and card, mobile
 * money and credit sales never need one. `entries` are the tendered payments.
 */
export function cashNeedsShift(context, shiftOpen, entries) {
  if (!context?.shifts_on || !context.require_shift_for_cash || shiftOpen) return false;
  return entries.some((e) => e.method === "cash");
}
