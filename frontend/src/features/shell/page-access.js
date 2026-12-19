/**
 * Who may see each signed-in page: any one of the listed permissions, or everyone for an
 * empty list. The menu and the page guard both read this, and both show nothing restricted
 * until the permissions are known. The server enforces every permission on its own.
 */
export const PAGE_ACCESS = Object.freeze({
  "/checkout/": ["sales.sale.create"],
  "/sales/": ["sales.sale.create", "sales.sale.view"],
  "/today/": ["sales.sale.create", "reporting.summary.view", "expenses.expense.record"],
  "/customers/": ["customers.customer.view"],
  "/shifts/": ["cash_management.shift.view", "cash_management.shift.operate"],
  "/products/": ["catalogue.product.create", "catalogue.product.edit", "inventory.stock.adjust"],
  "/stock/": ["inventory.stock.adjust", "inventory.transfer.send", "inventory.transfer.receive"],
  "/suppliers/": ["purchasing.supplier.view"],
  "/labels/": ["labels.label.print", "labels.template.manage"],
  "/pricing/": ["pricing.recommendation.run", "pricing.price_change.approve"],
  "/reports/": ["reporting.sales.view", "reporting.stock.view"],
  "/payments/": ["payments.reconciliation.view"],
  "/expenses/": ["expenses.expense.record", "expenses.expense.view"],
  "/fees/": ["pricing.fees.manage"],
  "/payment-account/": ["payments.account.manage"],
  "/dashboard/": ["organisations.organisation.view"],
  "/staff/": ["access_control.member.view"],
  "/approvals/": ["approvals.request.approve", "approvals.request.view"],
  "/audit/": ["audit.event.view"],
  "/roles/": ["access_control.role.view"],
  "/approval-rules/": ["approvals.request.view", "approvals.policy.manage"],
  "/move-report/": ["migration.data.export"],
  "/settings/": [],
  "/attention/": [],
  "/profile/": [],
});

const withSlash = (path) => (path.endsWith("/") ? path : `${path}/`);

/** True for pages anyone signed in may open. */
export function openToAll(path) {
  return PAGE_ACCESS[withSlash(path)]?.length === 0;
}

/** False while `permissions` are unknown, and for a page with no rule. */
export function canOpen(path, permissions) {
  const any = PAGE_ACCESS[withSlash(path)];
  if (!any) return false;
  return any.length === 0 || Boolean(permissions && any.some((p) => permissions.includes(p)));
}

/** Where to send someone who opened a page that is not theirs. */
export function firstAllowed(permissions) {
  return Object.keys(PAGE_ACCESS).find((path) => canOpen(path, permissions));
}
