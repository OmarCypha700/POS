/**
 * The manager's message for a `permission_changed` flag: something done on a till by someone
 * who was not allowed to do it (often a role changed while the till was offline). The server
 * names the action; flags from before step 4.10 have none and were all sales.
 */
const DONE = {
  "sale.completed": "Sold by someone who is no longer allowed to sell at that register. The sale was kept.",
  "sale.voided": "A sale was voided by someone not allowed to void or refund. The void and its refund were kept.",
  "sale.returned": "Items were returned by someone not allowed to give returns or refunds. The return and its refund were kept.",
  "customer.created": "A customer was added by someone not allowed to add customers. The customer was kept.",
  "customer.payment_recorded": "A customer's payment was taken by someone not allowed to take payments. The payment was kept.",
  "expense.recorded": "An expense was recorded by someone not allowed to record expenses. It was kept.",
  "shift.opened": "A till shift was opened by someone not allowed to run the till. It was kept.",
  "shift.closed": "A till shift was closed by someone not allowed to run the till. The count was kept.",
  "cash.movement_recorded": "Cash was put in or taken out of the drawer by someone not allowed to. It was kept.",
  "drawer.opened": "The cash drawer was opened by someone not allowed to open it. The opening was kept on record.",
};

export function permissionFlagMessage(details = {}) {
  return (
    DONE[details.action ?? "sale.completed"] ??
    "Done on a till by someone who is no longer allowed to do it. It was kept."
  );
}
