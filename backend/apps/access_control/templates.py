"""Default role templates (PRD §6.1). Copied into each tenant at sign-up.

Templates are starting points, not a fixed list: owners can edit their copies (except the
Business Owner role) and create custom roles. Permissions added in later phases must be
added to the relevant templates here; Business Owner receives them automatically.
"""

from apps.accounts import two_step

ORG_VIEW = "organisations.organisation.view"
BRANCH_VIEW = "organisations.branch.view"
REGISTER_VIEW = "organisations.register.view"
PRODUCT_VIEW = "catalogue.product.view"
COST_VIEW = "catalogue.cost.view"
STOCK_VIEW = "inventory.stock.view"
STOCK_ADJUST = "inventory.stock.adjust"
TRANSFER_SEND = "inventory.transfer.send"  # step 4.6
TRANSFER_RECEIVE = "inventory.transfer.receive"
STOCKTAKE_APPROVE = "inventory.stocktake.approve"  # D12: branch manager and above
SUPPLIER_VIEW = "purchasing.supplier.view"  # step 4.7
SUPPLIER_MANAGE = "purchasing.supplier.manage"
ORDER_MANAGE = "purchasing.order.manage"
GOODS_RECEIVE = "purchasing.goods.receive"
SUPPLIER_PAY = "purchasing.payment.record"
PURCHASING = [SUPPLIER_VIEW, SUPPLIER_MANAGE, ORDER_MANAGE, GOODS_RECEIVE]
PRODUCT_MANAGE = ["catalogue.product.create", "catalogue.product.edit"]
SALE_CREATE = "sales.sale.create"
SALE_VIEW = "sales.sale.view"
CONFLICT_VIEW = "sync.conflict.view"
CONFLICT_RESOLVE = "sync.conflict.resolve"
# Step 3.3: customers and debts. Cashiers may sell on credit and take payments by default
# (common practice: the cashier writes in the book); owners can remove it from the role.
CUSTOMER_VIEW = "customers.customer.view"
CUSTOMER_CREATE = "customers.customer.create"
CUSTOMER_EDIT = "customers.customer.edit"
PAYMENT_RECORD = "customers.payment.record"
CREDIT_GIVE = "sales.credit.give"
TILL_CUSTOMERS = [CUSTOMER_VIEW, CUSTOMER_CREATE, PAYMENT_RECORD, CREDIT_GIVE]
MANAGE_CUSTOMERS = [*TILL_CUSTOMERS, CUSTOMER_EDIT]
# Step 3.4: expenses. Recording money paid out is for supervisors and up by default, not
# cashiers (cash leaving the drawer); owners can add it to the Cashier role.
EXPENSE_RECORD = "expenses.expense.record"
EXPENSE_VIEW = "expenses.expense.view"
EXPENSE_CATEGORY_MANAGE = "expenses.category.manage"
# Step 3.5: the daily summary for a branch or the business (a device's own summary needs no
# permission: it only shows what was recorded on that device).
SUMMARY_VIEW = "reporting.summary.view"
REPORT_SALES = "reporting.sales.view"  # step 4.9: sales, payment, discount and shift reports
REPORT_STOCK = "reporting.stock.view"  # step 4.9: stock on hand and stock movements

# Till shifts and cash-up (step 4.1)
SHIFT_OPERATE = "cash_management.shift.operate"
SHIFT_VIEW = "cash_management.shift.view"
# Step 7.5 (doc 22 §5.7): opening the drawer without a sale, supervisor and above.
DRAWER_OPEN = "cash_management.drawer.open"
# Approvals (step 4.2, D4): cashiers ask; supervisors and above approve.
APPROVAL_ASK = "approvals.request.create"
APPROVAL_APPROVE = "approvals.request.approve"
APPROVAL_VIEW = "approvals.request.view"
APPROVAL_POLICY = "approvals.policy.manage"
# Discounts (step 4.3, D5). How much each role may give is a condition on the permission:
# {"max_percent": "5"}; no condition means no limit. Above the limit needs approval.
DISCOUNT_GIVE = "sales.discount.give"
DISCOUNT_LIMIT = "max_percent"
# Voids and returns (step 4.4, D4): anyone who sells may start one; the approval rules decide
# whether a supervisor or above must approve it.
RETURN_CREATE = "sales.return.create"
# Payments through the business's provider account (step 6.1, doc 21 D6-4, D6-5). Connecting
# the account is the owner's alone (Business Owner has every permission).
GATEWAY_USE = "payments.gateway.use"
PAYMENTS_VIEW = "payments.reconciliation.view"
PAYMENT_ATTACH = "payments.payment.attach"  # step 6.5: managers who sort out till problems
REFUND_MANAGE = "payments.refund.manage"  # step 6.4: the same managers
FEES_MANAGE = "pricing.fees.manage"  # step 6.6: owner (all) and general manager
PRICING_RUN = "pricing.recommendation.run"  # step 6.7: owner, general and inventory manager
PRICING_APPROVE = "pricing.price_change.approve"  # D6-9: owner and general manager
# Labels (step 7.1, doc 22 D7-9): shelf labels are floor work; templates are business-wide.
LABELS_PRINT = "labels.label.print"
LABELS_TEMPLATES = "labels.template.manage"

ALL_VIEW = [
    ORG_VIEW,
    BRANCH_VIEW,
    REGISTER_VIEW,
    "accounts.device.view",
    "access_control.member.view",
    "access_control.role.view",
    "access_control.permission.view",
    "subscriptions.subscription.view",
    "audit.event.view",
    "audit.event.export",
    PRODUCT_VIEW,
    COST_VIEW,
    STOCK_VIEW,
    SALE_VIEW,
    CONFLICT_VIEW,
    CUSTOMER_VIEW,
    EXPENSE_VIEW,
    SUMMARY_VIEW,
    REPORT_SALES,
    REPORT_STOCK,
    SHIFT_VIEW,
    APPROVAL_VIEW,
    SUPPLIER_VIEW,
]

# Step 5.5, paused: the permission exists only while two-step sign-in is switched on.
TWO_STEP_RESET = ["access_control.member.two_step_reset"] if two_step.ENABLED else []

OWNER = "business_owner"

ROLE_TEMPLATES = {
    OWNER: {
        "name": "Business Owner",
        "description": "Controls business-wide configuration, staff and ownership.",
        "is_system": True,
        "grants_all": True,
        "permissions": [],
    },
    "general_manager": {
        "name": "General Manager",
        "description": "Oversees all operations; cannot change ownership.",
        "permissions": ALL_VIEW
        + [
            "organisations.organisation.edit",
            "organisations.branch.create",
            "organisations.branch.edit",
            "organisations.register.create",
            "organisations.register.edit",
            "organisations.display.manage",  # doc 29: the customer screen's logo and promotions
            "accounts.device.revoke",
            "access_control.member.create",
            "access_control.member.edit",
            *TWO_STEP_RESET,  # step 5.5 (paused): a lost phone
            "access_control.member.unpause",  # step 5.6 (D-P9)
            "access_control.role.create",
            "access_control.role.edit",
            *PRODUCT_MANAGE,
            STOCK_ADJUST,
            TRANSFER_SEND,
            TRANSFER_RECEIVE,
            STOCKTAKE_APPROVE,
            SUPPLIER_MANAGE,
            ORDER_MANAGE,
            GOODS_RECEIVE,
            SUPPLIER_PAY,
            SALE_CREATE,
            CONFLICT_RESOLVE,
            CUSTOMER_CREATE,
            CUSTOMER_EDIT,
            PAYMENT_RECORD,
            CREDIT_GIVE,
            EXPENSE_RECORD,
            EXPENSE_CATEGORY_MANAGE,
            SHIFT_OPERATE,
            DRAWER_OPEN,
            APPROVAL_ASK,
            DISCOUNT_GIVE,
            RETURN_CREATE,
            APPROVAL_APPROVE,
            APPROVAL_POLICY,
            GATEWAY_USE,
            PAYMENTS_VIEW,
            PAYMENT_ATTACH,
            REFUND_MANAGE,
            FEES_MANAGE,
            PRICING_RUN,
            PRICING_APPROVE,
            LABELS_PRINT,
            LABELS_TEMPLATES,
        ],
    },
    "branch_manager": {
        "name": "Branch Manager",
        "description": "Manages operations in assigned branches.",
        "conditions": {DISCOUNT_GIVE: {DISCOUNT_LIMIT: "20"}},
        "permissions": [
            ORG_VIEW,
            BRANCH_VIEW,
            "organisations.branch.edit",
            REGISTER_VIEW,
            "organisations.register.create",
            "organisations.register.edit",
            "accounts.device.view",
            "accounts.device.revoke",
            "access_control.member.view",
            "access_control.role.view",
            "access_control.permission.view",
            "audit.event.view",
            PRODUCT_VIEW,
            COST_VIEW,
            STOCK_VIEW,
            STOCK_ADJUST,
            TRANSFER_SEND,
            TRANSFER_RECEIVE,
            STOCKTAKE_APPROVE,
            SUPPLIER_VIEW,
            ORDER_MANAGE,
            GOODS_RECEIVE,
            SALE_CREATE,
            SALE_VIEW,
            CONFLICT_VIEW,
            CONFLICT_RESOLVE,
            *MANAGE_CUSTOMERS,
            EXPENSE_RECORD,
            EXPENSE_VIEW,
            EXPENSE_CATEGORY_MANAGE,
            SUMMARY_VIEW,
            REPORT_SALES,
            REPORT_STOCK,
            SHIFT_OPERATE,
            DRAWER_OPEN,
            SHIFT_VIEW,
            APPROVAL_ASK,
            DISCOUNT_GIVE,
            RETURN_CREATE,
            APPROVAL_APPROVE,
            APPROVAL_VIEW,
            GATEWAY_USE,
            PAYMENTS_VIEW,
            PAYMENT_ATTACH,
            REFUND_MANAGE,
            LABELS_PRINT,
        ],
    },
    "supervisor": {
        "name": "Supervisor",
        "description": "Supervises cashiers at assigned branches.",
        "conditions": {DISCOUNT_GIVE: {DISCOUNT_LIMIT: "10"}},
        "permissions": [
            ORG_VIEW,
            BRANCH_VIEW,
            REGISTER_VIEW,
            "accounts.device.view",
            "access_control.member.view",
            PRODUCT_VIEW,
            STOCK_VIEW,
            TRANSFER_RECEIVE,
            SALE_CREATE,
            SALE_VIEW,
            CONFLICT_VIEW,
            *TILL_CUSTOMERS,
            EXPENSE_RECORD,
            EXPENSE_VIEW,
            SUMMARY_VIEW,
            SHIFT_OPERATE,
            DRAWER_OPEN,
            SHIFT_VIEW,
            APPROVAL_ASK,
            DISCOUNT_GIVE,
            RETURN_CREATE,
            APPROVAL_APPROVE,
            APPROVAL_VIEW,
            GATEWAY_USE,
            LABELS_PRINT,
        ],
    },
    "cashier": {
        "name": "Cashier",
        "description": "Processes sales at assigned registers.",
        "conditions": {DISCOUNT_GIVE: {DISCOUNT_LIMIT: "5"}},
        "permissions": [
            ORG_VIEW,
            BRANCH_VIEW,
            REGISTER_VIEW,
            PRODUCT_VIEW,
            STOCK_VIEW,
            SALE_CREATE,
            SALE_VIEW,
            *TILL_CUSTOMERS,
            SHIFT_OPERATE,
            APPROVAL_ASK,
            DISCOUNT_GIVE,
            RETURN_CREATE,
            GATEWAY_USE,
        ],
    },
    "inventory_manager": {
        "name": "Inventory Manager",
        "description": "Manages products, prices, stock and purchasing.",
        "permissions": [
            ORG_VIEW,
            BRANCH_VIEW,
            REGISTER_VIEW,
            PRODUCT_VIEW,
            *PRODUCT_MANAGE,
            COST_VIEW,
            STOCK_VIEW,
            STOCK_ADJUST,
            TRANSFER_SEND,
            TRANSFER_RECEIVE,
            *PURCHASING,
            REPORT_STOCK,
            APPROVAL_ASK,  # large stocktake differences (D12)
            SALE_VIEW,
            CONFLICT_VIEW,
            CONFLICT_RESOLVE,  # negative-stock items are theirs to sort out
            PRICING_RUN,  # step 6.7: suggests prices; a manager approves them
            LABELS_PRINT,
            LABELS_TEMPLATES,
        ],
    },
    "stock_clerk": {
        "name": "Stock Clerk",
        "description": "Counts and adjusts stock at assigned branches.",
        "permissions": [
            ORG_VIEW,
            BRANCH_VIEW,
            PRODUCT_VIEW,
            STOCK_VIEW,
            STOCK_ADJUST,
            TRANSFER_RECEIVE,
            APPROVAL_ASK,  # large stocktake differences (D12)
        ],
    },
    "accountant": {
        "name": "Accountant",
        "description": "Views financial records and reports across authorised branches.",
        "permissions": [
            ORG_VIEW,
            BRANCH_VIEW,
            REGISTER_VIEW,
            "access_control.member.view",
            "subscriptions.subscription.view",
            "audit.event.view",
            "audit.event.export",
            PRODUCT_VIEW,
            COST_VIEW,
            STOCK_VIEW,
            SALE_VIEW,
            CONFLICT_VIEW,
            CUSTOMER_VIEW,
            EXPENSE_VIEW,
            SUMMARY_VIEW,
            REPORT_SALES,
            REPORT_STOCK,
            SHIFT_VIEW,
            SUPPLIER_VIEW,
            SUPPLIER_PAY,
            PAYMENTS_VIEW,
        ],
    },
    "auditor": {
        "name": "Auditor (read-only)",
        "description": "Read-only access to records and the audit log.",
        "permissions": ALL_VIEW,
    },
}
