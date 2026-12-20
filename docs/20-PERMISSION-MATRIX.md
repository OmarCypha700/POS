# 20 — Permission Matrix (generated)

**Generated** by `backend/tests/permission_matrix.py` from the code; do not edit by hand. The same data is in `contracts/permission-matrix.json`, and `tests/test_permission_matrix.py` fails if either file differs from the code, so any change to who may do what is seen in review (doc 19 §5.1).

**Roles:** Cash = cashier, Sup = supervisor, Clerk = stock clerk, Inv = inventory manager, BrM = branch manager, GM = general manager, Acct = accountant, Aud = auditor, Own = business owner.

A role given for some branches or tills has the same ticks, but only for records there. The owner holds every permission, including any added later.

## 1. Permissions by role

| Permission | Cash | Sup | Clerk | Inv | BrM | GM | Acct | Aud | Own |
| --- | --- | --- | --- | --- | --- | --- | --- | --- | --- |
| `access_control.member.create` Add staff members |  |  |  |  |  | ✓ |  |  | ✓ |
| `access_control.member.edit` Change staff status and role assignments |  |  |  |  |  | ✓ |  |  | ✓ |
| `access_control.member.unpause` Let someone sign in again after too many wrong passwords |  |  |  |  |  | ✓ |  |  | ✓ |
| `access_control.member.view` View staff members |  | ✓ |  |  | ✓ | ✓ | ✓ | ✓ | ✓ |
| `access_control.permission.view` See the list of permissions |  |  |  |  | ✓ | ✓ |  | ✓ | ✓ |
| `access_control.role.create` Make custom roles, by copying a role |  |  |  |  |  | ✓ |  |  | ✓ |
| `access_control.role.edit` Change and delete custom roles |  |  |  |  |  | ✓ |  |  | ✓ |
| `access_control.role.view` View roles |  |  |  |  | ✓ | ✓ |  | ✓ | ✓ |
| `accounts.device.revoke` Block a phone or computer from the business |  |  |  |  | ✓ | ✓ |  |  | ✓ |
| `accounts.device.view` View the business's phones and computers |  | ✓ |  |  | ✓ | ✓ |  | ✓ | ✓ |
| `approvals.policy.manage` Change the approval rules and each role's discount limit |  |  |  |  |  | ✓ |  |  | ✓ |
| `approvals.request.approve` Approve or decline other staff's requests (refunds, voids), with a PIN at the till or from their own device |  | ✓ |  |  | ✓ | ✓ |  |  | ✓ |
| `approvals.request.create` Ask a manager to approve an action, such as a refund or a void, at the till | ✓ | ✓ | ✓ | ✓ | ✓ | ✓ |  |  | ✓ |
| `approvals.request.view` View approval requests and decisions |  | ✓ |  |  | ✓ | ✓ |  | ✓ | ✓ |
| `audit.event.export` Download the audit log for a period, with its fingerprints |  |  |  |  |  | ✓ | ✓ | ✓ | ✓ |
| `audit.event.view` View the audit log |  |  |  |  | ✓ | ✓ | ✓ | ✓ | ✓ |
| `cash_management.drawer.open` Open the cash drawer without a sale (always recorded in the audit log) |  | ✓ |  |  | ✓ | ✓ |  |  | ✓ |
| `cash_management.shift.operate` Open and close a till shift, and record cash paid in, paid out and sent to the safe | ✓ | ✓ |  |  | ✓ | ✓ |  |  | ✓ |
| `cash_management.shift.view` View shifts, cash counts and differences |  | ✓ |  |  | ✓ | ✓ | ✓ | ✓ | ✓ |
| `catalogue.cost.view` See cost prices and margins |  |  |  | ✓ | ✓ | ✓ | ✓ | ✓ | ✓ |
| `catalogue.product.create` Add products |  |  |  | ✓ |  | ✓ |  |  | ✓ |
| `catalogue.product.edit` Edit products, barcodes and prices |  |  |  | ✓ |  | ✓ |  |  | ✓ |
| `catalogue.product.view` View products and prices | ✓ | ✓ | ✓ | ✓ | ✓ | ✓ | ✓ | ✓ | ✓ |
| `customers.customer.create` Add customers | ✓ | ✓ |  |  | ✓ | ✓ |  |  | ✓ |
| `customers.customer.edit` Edit customer details and credit limits |  |  |  |  | ✓ | ✓ |  |  | ✓ |
| `customers.customer.view` View customers and what they owe | ✓ | ✓ |  |  | ✓ | ✓ | ✓ | ✓ | ✓ |
| `customers.payment.record` Record payments from customers towards what they owe | ✓ | ✓ |  |  | ✓ | ✓ |  |  | ✓ |
| `expenses.category.manage` Add, rename and archive expense categories |  |  |  |  | ✓ | ✓ |  |  | ✓ |
| `expenses.expense.record` Record money paid out of the business (expenses) |  | ✓ |  |  | ✓ | ✓ |  |  | ✓ |
| `expenses.expense.view` View expenses |  | ✓ |  |  | ✓ | ✓ | ✓ | ✓ | ✓ |
| `inventory.stock.adjust` Adjust stock, record opening stock and count stocktakes |  |  | ✓ | ✓ | ✓ | ✓ |  |  | ✓ |
| `inventory.stock.view` View stock levels and movements | ✓ | ✓ | ✓ | ✓ | ✓ | ✓ | ✓ | ✓ | ✓ |
| `inventory.stocktake.approve` Approve large stocktake differences |  |  |  |  | ✓ | ✓ |  |  | ✓ |
| `inventory.transfer.receive` Receive stock sent from another branch |  | ✓ | ✓ | ✓ | ✓ | ✓ |  |  | ✓ |
| `inventory.transfer.send` Send stock to another branch, or call a transfer back |  |  |  | ✓ | ✓ | ✓ |  |  | ✓ |
| `labels.label.print` Print price labels and see which are out of date |  | ✓ |  | ✓ | ✓ | ✓ |  |  | ✓ |
| `labels.template.manage` Create and change label templates |  |  |  | ✓ |  | ✓ |  |  | ✓ |
| `migration.data.export` Download all of the business's data |  |  |  |  |  |  |  |  | ✓ |
| `organisations.branch.create` Add branches |  |  |  |  |  | ✓ |  |  | ✓ |
| `organisations.branch.edit` Edit or deactivate branches |  |  |  |  | ✓ | ✓ |  |  | ✓ |
| `organisations.branch.view` View branches | ✓ | ✓ | ✓ | ✓ | ✓ | ✓ | ✓ | ✓ | ✓ |
| `organisations.display.manage` Set the customer screen's logo and promotions |  |  |  |  |  | ✓ |  |  | ✓ |
| `organisations.organisation.edit` Edit business details |  |  |  |  |  | ✓ |  |  | ✓ |
| `organisations.organisation.view` View business details | ✓ | ✓ | ✓ | ✓ | ✓ | ✓ | ✓ | ✓ | ✓ |
| `organisations.register.create` Add tills (registers) |  |  |  |  | ✓ | ✓ |  |  | ✓ |
| `organisations.register.edit` Rename or deactivate tills |  |  |  |  | ✓ | ✓ |  |  | ✓ |
| `organisations.register.view` View tills | ✓ | ✓ |  | ✓ | ✓ | ✓ | ✓ | ✓ | ✓ |
| `payments.account.manage` Connect and manage the business's payment-provider account |  |  |  |  |  |  |  |  | ✓ |
| `payments.gateway.use` Ask the customer to pay through the payment provider at a till | ✓ | ✓ |  |  | ✓ | ✓ |  |  | ✓ |
| `payments.payment.attach` Attach a provider payment that was not used to its sale |  |  |  |  | ✓ | ✓ |  |  | ✓ |
| `payments.reconciliation.view` View payments confirmed by the provider |  |  |  |  | ✓ | ✓ | ✓ |  | ✓ |
| `payments.refund.manage` Approve and manage refunds through the payment provider |  |  |  |  | ✓ | ✓ |  |  | ✓ |
| `pricing.fees.manage` Enter the payment fee schedules the business pays |  |  |  |  |  | ✓ |  |  | ✓ |
| `pricing.price_change.approve` Approve prices suggested by the pricing assistant |  |  |  |  |  | ✓ |  |  | ✓ |
| `pricing.recommendation.run` Run the pricing assistant and ask for its prices |  |  |  | ✓ |  | ✓ |  |  | ✓ |
| `purchasing.goods.receive` Record goods received from a supplier, with their cost |  |  |  | ✓ | ✓ | ✓ |  |  | ✓ |
| `purchasing.order.manage` Create, send, close and cancel purchase orders |  |  |  | ✓ | ✓ | ✓ |  |  | ✓ |
| `purchasing.payment.record` Record payments to suppliers |  |  |  |  |  | ✓ | ✓ |  | ✓ |
| `purchasing.supplier.manage` Add and edit suppliers |  |  |  | ✓ |  | ✓ |  |  | ✓ |
| `purchasing.supplier.view` View suppliers, purchase orders, goods received and balances |  |  |  | ✓ | ✓ | ✓ | ✓ | ✓ | ✓ |
| `reporting.sales.view` View sales, payment, discount, refund and shift reports and download them as CSV |  |  |  |  | ✓ | ✓ | ✓ | ✓ | ✓ |
| `reporting.stock.view` View stock on hand and stock movement reports and download CSV |  |  |  | ✓ | ✓ | ✓ | ✓ | ✓ | ✓ |
| `reporting.summary.view` View the daily summary for the business or its branches |  | ✓ |  |  | ✓ | ✓ | ✓ | ✓ | ✓ |
| `sales.credit.give` Sell on credit to a customer | ✓ | ✓ |  |  | ✓ | ✓ |  |  | ✓ |
| `sales.discount.give` Give discounts, up to the role's limit; above it needs approval | ✓ | ✓ |  |  | ✓ | ✓ |  |  | ✓ |
| `sales.return.create` Void sales and take returns; approval rules apply | ✓ | ✓ |  |  | ✓ | ✓ |  |  | ✓ |
| `sales.sale.create` Ring up sales at a register | ✓ | ✓ |  |  | ✓ | ✓ |  |  | ✓ |
| `sales.sale.view` View sales history | ✓ | ✓ |  | ✓ | ✓ | ✓ | ✓ | ✓ | ✓ |
| `subscriptions.subscription.view` View the plan and its limits |  |  |  |  |  | ✓ | ✓ | ✓ | ✓ |
| `sync.conflict.resolve` Resolve or dismiss items needing attention |  |  |  | ✓ | ✓ | ✓ |  |  | ✓ |
| `sync.conflict.view` See items needing attention after sync |  | ✓ |  | ✓ | ✓ | ✓ | ✓ | ✓ | ✓ |

## 2. Limits

- branch manager: `sales.discount.give` max_percent 20
- cashier: `sales.discount.give` max_percent 5
- supervisor: `sales.discount.give` max_percent 10
- every other role holding `sales.discount.give`: no limit

## 3. Endpoints

Each endpoint and the permission it needs; who holds it is in §1. `GET /api/v1/audit-events/export` also needs that permission for the whole business: given for some branches only, it is refused (`whole_business_only`), because an export proves the whole chain (step 5.4).

| Method | Path | Permission |
| --- | --- | --- |
| GET | `/api/v1/approvals/discount-limits` | `approvals.request.view` |
| PATCH | `/api/v1/approvals/discount-limits/{role_id}` | `approvals.policy.manage` |
| GET | `/api/v1/approvals/my-pin` | `(any signed-in person)` |
| PUT | `/api/v1/approvals/my-pin` | `(any signed-in person)` |
| GET | `/api/v1/approvals/offline-keys` | `(any signed-in person)` |
| POST | `/api/v1/approvals/offline-keys` | `approvals.request.create` |
| POST | `/api/v1/approvals/offline-keys/{pk}/revoke` | `(any signed-in person)` |
| GET | `/api/v1/approvals/policies` | `approvals.request.view` |
| PATCH | `/api/v1/approvals/policies/{action_code}` | `approvals.policy.manage` |
| GET | `/api/v1/approvals/requests` | `approvals.request.view` |
| POST | `/api/v1/approvals/requests` | `approvals.request.create` |
| GET | `/api/v1/approvals/requests/{pk}` | `(any signed-in person)` |
| POST | `/api/v1/approvals/requests/{pk}/approve-with-pin` | `approvals.request.create` |
| GET | `/api/v1/approvals/requests/{pk}/approvers` | `approvals.request.create` |
| POST | `/api/v1/approvals/requests/{pk}/cancel` | `approvals.request.create` |
| POST | `/api/v1/approvals/requests/{pk}/decide` | `approvals.request.approve` |
| GET | `/api/v1/audit-events` | `audit.event.view` |
| GET | `/api/v1/audit-events/export` | `audit.event.export` |
| GET | `/api/v1/audit-events/filters` | `audit.event.view` |
| GET | `/api/v1/audit-events/{pk}` | `audit.event.view` |
| GET | `/api/v1/auth/installation` | `(public)` |
| POST | `/api/v1/auth/login` | `(public)` |
| POST | `/api/v1/auth/logout` | `(any signed-in person)` |
| GET | `/api/v1/auth/me` | `(any signed-in person)` |
| POST | `/api/v1/auth/me/password` | `(any signed-in person)` |
| POST | `/api/v1/auth/refresh` | `(public)` |
| POST | `/api/v1/auth/signup` | `(public)` |
| GET | `/api/v1/branches` | `organisations.branch.view` |
| POST | `/api/v1/branches` | `organisations.branch.create` |
| GET | `/api/v1/branches/{pk}` | `organisations.branch.view` |
| PATCH | `/api/v1/branches/{pk}` | `organisations.branch.edit` |
| GET | `/api/v1/categories` | `catalogue.product.view` |
| POST | `/api/v1/categories` | `catalogue.product.edit` |
| GET | `/api/v1/categories/{pk}` | `catalogue.product.view` |
| PATCH | `/api/v1/categories/{pk}` | `catalogue.product.edit` |
| GET | `/api/v1/conflicts` | `sync.conflict.view` |
| GET | `/api/v1/conflicts/{pk}` | `sync.conflict.view` |
| POST | `/api/v1/conflicts/{pk}/close` | `sync.conflict.resolve` |
| GET | `/api/v1/customers` | `customers.customer.view` |
| GET | `/api/v1/customers/{pk}` | `customers.customer.view` |
| PATCH | `/api/v1/customers/{pk}` | `customers.customer.edit` |
| GET | `/api/v1/customers/{pk}/statement` | `customers.customer.view` |
| GET | `/api/v1/data-export` | `migration.data.export` |
| GET | `/api/v1/devices` | `accounts.device.view` |
| POST | `/api/v1/devices/current/register` | `(any signed-in person)` |
| GET | `/api/v1/devices/{pk}` | `accounts.device.view` |
| POST | `/api/v1/devices/{pk}/revoke` | `accounts.device.revoke` |
| GET | `/api/v1/display` | `(any signed-in person)` |
| GET | `/api/v1/display-slides` | `organisations.display.manage` |
| POST | `/api/v1/display-slides` | `organisations.display.manage` |
| PATCH | `/api/v1/display-slides/{pk}` | `organisations.display.manage` |
| DELETE | `/api/v1/display-slides/{pk}` | `organisations.display.manage` |
| GET | `/api/v1/expense-categories` | `expenses.expense.view` |
| POST | `/api/v1/expense-categories` | `expenses.category.manage` |
| GET | `/api/v1/expense-categories/{pk}` | `expenses.expense.view` |
| PATCH | `/api/v1/expense-categories/{pk}` | `expenses.category.manage` |
| GET | `/api/v1/expenses` | `expenses.expense.view` |
| GET | `/api/v1/expenses/totals` | `expenses.expense.view` |
| GET | `/api/v1/expenses/{pk}` | `expenses.expense.view` |
| GET | `/api/v1/fee-schedules` | `pricing.fees.manage` |
| POST | `/api/v1/fee-schedules` | `pricing.fees.manage` |
| POST | `/api/v1/fee-schedules/estimate` | `pricing.fees.manage` |
| GET | `/api/v1/fee-schedules/ways` | `pricing.fees.manage` |
| GET | `/api/v1/fee-schedules/{pk}` | `pricing.fees.manage` |
| PATCH | `/api/v1/fee-schedules/{pk}` | `pricing.fees.manage` |
| GET | `/api/v1/goods-receipts` | `purchasing.supplier.view` |
| POST | `/api/v1/goods-receipts` | `purchasing.goods.receive` |
| GET | `/api/v1/goods-receipts/{pk}` | `purchasing.supplier.view` |
| GET | `/api/v1/item-exports` | `catalogue.product.view` |
| GET | `/api/v1/item-imports` | `catalogue.product.create` |
| POST | `/api/v1/item-imports` | `catalogue.product.create` |
| GET | `/api/v1/label-print-jobs` | `labels.label.print` |
| POST | `/api/v1/label-print-jobs` | `labels.label.print` |
| POST | `/api/v1/label-print-jobs/preview` | `labels.label.print` |
| GET | `/api/v1/label-print-jobs/{pk}` | `labels.label.print` |
| GET | `/api/v1/label-print-jobs/{pk}/pdf` | `labels.label.print` |
| GET | `/api/v1/label-status` | `labels.label.print` |
| POST | `/api/v1/label-status/mark-done` | `labels.label.print` |
| GET | `/api/v1/label-templates` | `labels.label.print` |
| POST | `/api/v1/label-templates` | `labels.template.manage` |
| GET | `/api/v1/label-templates/{pk}` | `labels.label.print` |
| PATCH | `/api/v1/label-templates/{pk}` | `labels.template.manage` |
| GET | `/api/v1/label-templates/{pk}/test-page` | `labels.label.print` |
| GET | `/api/v1/members` | `access_control.member.view` |
| POST | `/api/v1/members` | `access_control.member.create` |
| GET | `/api/v1/members/{pk}` | `access_control.member.view` |
| PATCH | `/api/v1/members/{pk}` | `access_control.member.edit` |
| POST | `/api/v1/members/{pk}/assignments` | `access_control.member.edit` |
| DELETE | `/api/v1/members/{pk}/assignments/{assignment_id}` | `access_control.member.edit` |
| POST | `/api/v1/members/{pk}/password` | `access_control.member.edit` |
| POST | `/api/v1/members/{pk}/unpause` | `access_control.member.unpause` |
| GET | `/api/v1/move-report` | `migration.data.export` |
| GET | `/api/v1/move-report/file` | `migration.data.export` |
| GET | `/api/v1/organisation` | `organisations.organisation.view` |
| PATCH | `/api/v1/organisation` | `organisations.organisation.edit` |
| GET | `/api/v1/organisation/display` | `organisations.display.manage` |
| PATCH | `/api/v1/organisation/display` | `organisations.display.manage` |
| GET | `/api/v1/organisation/features` | `organisations.organisation.edit` |
| PATCH | `/api/v1/organisation/features` | `organisations.organisation.edit` |
| GET | `/api/v1/payment-accounts` | `payments.account.manage` |
| POST | `/api/v1/payment-accounts` | `payments.account.manage` |
| GET | `/api/v1/payment-accounts/providers` | `payments.account.manage` |
| GET | `/api/v1/payment-accounts/{pk}` | `payments.account.manage` |
| PATCH | `/api/v1/payment-accounts/{pk}` | `payments.account.manage` |
| POST | `/api/v1/payment-accounts/{pk}/check` | `payments.account.manage` |
| GET | `/api/v1/payment-attempts` | `payments.reconciliation.view` |
| POST | `/api/v1/payment-attempts` | `payments.gateway.use` |
| GET | `/api/v1/payment-attempts/{pk}` | `payments.gateway.use` |
| POST | `/api/v1/payment-attempts/{pk}/cancel` | `payments.gateway.use` |
| POST | `/api/v1/payment-attempts/{pk}/check` | `payments.reconciliation.view` |
| POST | `/api/v1/payment-attempts/{pk}/refund` | `payments.refund.manage` |
| GET | `/api/v1/payment-refunds` | `payments.reconciliation.view` |
| GET | `/api/v1/payment-refunds/{pk}` | `payments.reconciliation.view` |
| POST | `/api/v1/payment-refunds/{pk}/approve` | `payments.refund.manage` |
| POST | `/api/v1/payment-refunds/{pk}/close` | `payments.refund.manage` |
| POST | `/api/v1/payment-settlements/fetch` | `payments.reconciliation.view` |
| POST | `/api/v1/payments/webhooks/{provider}/{account_id}` | `(public)` |
| GET | `/api/v1/permissions` | `access_control.permission.view` |
| GET | `/api/v1/price-runs` | `pricing.recommendation.run` |
| POST | `/api/v1/price-runs` | `pricing.recommendation.run` |
| GET | `/api/v1/price-runs/{pk}` | `pricing.recommendation.run` |
| POST | `/api/v1/price-runs/{pk}/apply` | `pricing.recommendation.run` |
| POST | `/api/v1/price-runs/{pk}/approve` | `pricing.price_change.approve` |
| POST | `/api/v1/price-runs/{pk}/ask` | `pricing.recommendation.run` |
| POST | `/api/v1/price-runs/{pk}/decline` | `pricing.price_change.approve` |
| POST | `/api/v1/price-runs/{pk}/withdraw` | `pricing.recommendation.run` |
| GET | `/api/v1/products` | `catalogue.product.view` |
| POST | `/api/v1/products` | `catalogue.product.create` |
| POST | `/api/v1/products/give-barcodes` | `catalogue.product.edit` |
| GET | `/api/v1/products/{pk}` | `catalogue.product.view` |
| PATCH | `/api/v1/products/{pk}` | `catalogue.product.edit` |
| POST | `/api/v1/products/{pk}/price` | `catalogue.product.edit` |
| GET | `/api/v1/products/{pk}/prices` | `catalogue.product.view` |
| POST | `/api/v1/products/{pk}/variant-order` | `catalogue.product.edit` |
| POST | `/api/v1/products/{pk}/variants` | `catalogue.product.edit` |
| PATCH | `/api/v1/products/{pk}/variants/{variant_id}` | `catalogue.product.edit` |
| GET | `/api/v1/purchase-orders` | `purchasing.supplier.view` |
| POST | `/api/v1/purchase-orders` | `purchasing.order.manage` |
| GET | `/api/v1/purchase-orders/{pk}` | `purchasing.supplier.view` |
| PATCH | `/api/v1/purchase-orders/{pk}` | `purchasing.order.manage` |
| POST | `/api/v1/purchase-orders/{pk}/cancel` | `purchasing.order.manage` |
| POST | `/api/v1/purchase-orders/{pk}/close` | `purchasing.order.manage` |
| POST | `/api/v1/purchase-orders/{pk}/place` | `purchasing.order.manage` |
| GET | `/api/v1/registers` | `organisations.register.view` |
| POST | `/api/v1/registers` | `organisations.register.create` |
| GET | `/api/v1/registers/{pk}` | `organisations.register.view` |
| PATCH | `/api/v1/registers/{pk}` | `organisations.register.edit` |
| GET | `/api/v1/reports/daily-summary` | `reporting.summary.view` |
| GET | `/api/v1/reports/payment-mix` | `pricing.recommendation.run` |
| GET | `/api/v1/reports/payments/{key}` | `payments.reconciliation.view` |
| GET | `/api/v1/reports/plan-usage` | `subscriptions.subscription.view` |
| GET | `/api/v1/reports/sales/{key}` | `reporting.sales.view` |
| GET | `/api/v1/reports/stock/{key}` | `reporting.stock.view` |
| GET | `/api/v1/roles` | `access_control.role.view` |
| POST | `/api/v1/roles` | `access_control.role.create` |
| GET | `/api/v1/roles/{pk}` | `access_control.role.view` |
| PATCH | `/api/v1/roles/{pk}` | `access_control.role.edit` |
| DELETE | `/api/v1/roles/{pk}` | `access_control.role.edit` |
| POST | `/api/v1/roles/{pk}/copy` | `access_control.role.create` |
| GET | `/api/v1/sales` | `sales.sale.view` |
| GET | `/api/v1/sales/{pk}` | `sales.sale.view` |
| POST | `/api/v1/sales/{pk}/attach-payment` | `payments.payment.attach` |
| GET | `/api/v1/shifts` | `cash_management.shift.view` |
| GET | `/api/v1/shifts/{pk}` | `cash_management.shift.view` |
| POST | `/api/v1/stock-adjustments` | `inventory.stock.adjust` |
| GET | `/api/v1/stock-batches` | `inventory.stock.view` |
| POST | `/api/v1/stock-batches/count` | `inventory.stock.adjust` |
| GET | `/api/v1/stock-batches/unbatched` | `inventory.stock.view` |
| GET | `/api/v1/stock-levels` | `inventory.stock.view` |
| GET | `/api/v1/stock-levels/{pk}` | `inventory.stock.view` |
| GET | `/api/v1/stock-movements` | `inventory.stock.view` |
| GET | `/api/v1/stock-movements/{pk}` | `inventory.stock.view` |
| GET | `/api/v1/stock-transfers` | `inventory.stock.view` |
| POST | `/api/v1/stock-transfers` | `inventory.transfer.send` |
| GET | `/api/v1/stock-transfers/{pk}` | `inventory.stock.view` |
| POST | `/api/v1/stock-transfers/{pk}/cancel` | `inventory.transfer.send` |
| POST | `/api/v1/stock-transfers/{pk}/receive` | `inventory.transfer.receive` |
| GET | `/api/v1/stocktakes` | `inventory.stock.view` |
| POST | `/api/v1/stocktakes` | `inventory.stock.adjust` |
| GET | `/api/v1/stocktakes/{pk}` | `inventory.stock.view` |
| POST | `/api/v1/stocktakes/{pk}/apply` | `inventory.stock.adjust` |
| POST | `/api/v1/stocktakes/{pk}/approve` | `inventory.stocktake.approve` |
| POST | `/api/v1/stocktakes/{pk}/cancel` | `inventory.stock.adjust` |
| POST | `/api/v1/stocktakes/{pk}/count` | `inventory.stock.adjust` |
| POST | `/api/v1/stocktakes/{pk}/decline` | `inventory.stocktake.approve` |
| POST | `/api/v1/stocktakes/{pk}/reopen` | `inventory.stock.adjust` |
| POST | `/api/v1/stocktakes/{pk}/submit` | `inventory.stock.adjust` |
| GET | `/api/v1/subscription` | `subscriptions.subscription.view` |
| GET | `/api/v1/suppliers` | `purchasing.supplier.view` |
| POST | `/api/v1/suppliers` | `purchasing.supplier.manage` |
| GET | `/api/v1/suppliers/{pk}` | `purchasing.supplier.view` |
| PATCH | `/api/v1/suppliers/{pk}` | `purchasing.supplier.manage` |
| GET | `/api/v1/suppliers/{pk}/ledger` | `purchasing.supplier.view` |
| POST | `/api/v1/suppliers/{pk}/payments` | `purchasing.payment.record` |
| GET | `/api/v1/sync/bootstrap` | `catalogue.product.view` |
| GET | `/api/v1/sync/pull` | `catalogue.product.view` |
| POST | `/api/v1/sync/push` | `(any signed-in person)` |
| GET | `/api/v1/sync/status` | `(any signed-in person)` |

## 4. Till events

Accepted from anyone signed in on the till; from someone without the permission they are still accepted (never lost) and flagged `permission_changed` (`credit_not_allowed` for credit) for a manager.

| Event | Permission | Cash | Sup | Clerk | Inv | BrM | GM | Acct | Aud | Own |
| --- | --- | --- | --- | --- | --- | --- | --- | --- | --- | --- |
| cash.movement_recorded | `cash_management.shift.operate` | ✓ | ✓ | flag | flag | ✓ | ✓ | flag | flag | ✓ |
| customer.created | `customers.customer.create` | ✓ | ✓ | flag | flag | ✓ | ✓ | flag | flag | ✓ |
| customer.payment_recorded | `customers.payment.record` | ✓ | ✓ | flag | flag | ✓ | ✓ | flag | flag | ✓ |
| drawer.opened | `cash_management.drawer.open`, `sales.sale.create` | flag | ✓ | flag | flag | ✓ | ✓ | flag | flag | ✓ |
| expense.recorded | `expenses.expense.record` | flag | ✓ | flag | flag | ✓ | ✓ | flag | flag | ✓ |
| sale.completed | `sales.sale.create`, `sales.credit.give` | ✓ | ✓ | flag | flag | ✓ | ✓ | flag | flag | ✓ |
| sale.returned | `sales.return.create` | ✓ | ✓ | flag | flag | ✓ | ✓ | flag | flag | ✓ |
| sale.voided | `sales.return.create` | ✓ | ✓ | flag | flag | ✓ | ✓ | flag | flag | ✓ |
| shift.closed | `cash_management.shift.operate` | ✓ | ✓ | flag | flag | ✓ | ✓ | flag | flag | ✓ |
| shift.opened | `cash_management.shift.operate` | ✓ | ✓ | flag | flag | ✓ | ✓ | flag | flag | ✓ |
