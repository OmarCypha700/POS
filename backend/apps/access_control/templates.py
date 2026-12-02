"""Default role templates (PRD §6.1). Copied into each tenant at sign-up.

Templates are starting points, not a fixed list: owners can edit their copies (except the
Business Owner role) and create custom roles. Permissions added in later phases must be
added to the relevant templates here; Business Owner receives them automatically.
"""

ORG_VIEW = "organisations.organisation.view"
BRANCH_VIEW = "organisations.branch.view"
REGISTER_VIEW = "organisations.register.view"
PRODUCT_VIEW = "catalogue.product.view"
COST_VIEW = "catalogue.cost.view"
STOCK_VIEW = "inventory.stock.view"
STOCK_ADJUST = "inventory.stock.adjust"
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
    PRODUCT_VIEW,
    COST_VIEW,
    STOCK_VIEW,
    SALE_VIEW,
    CONFLICT_VIEW,
    CUSTOMER_VIEW,
    EXPENSE_VIEW,
    SUMMARY_VIEW,
]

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
            "accounts.device.revoke",
            "access_control.member.create",
            "access_control.member.edit",
            "access_control.role.create",
            "access_control.role.edit",
            *PRODUCT_MANAGE,
            STOCK_ADJUST,
            SALE_CREATE,
            CONFLICT_RESOLVE,
            CUSTOMER_CREATE,
            CUSTOMER_EDIT,
            PAYMENT_RECORD,
            CREDIT_GIVE,
            EXPENSE_RECORD,
            EXPENSE_CATEGORY_MANAGE,
        ],
    },
    "branch_manager": {
        "name": "Branch Manager",
        "description": "Manages operations in assigned branches.",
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
            SALE_CREATE,
            SALE_VIEW,
            CONFLICT_VIEW,
            CONFLICT_RESOLVE,
            *MANAGE_CUSTOMERS,
            EXPENSE_RECORD,
            EXPENSE_VIEW,
            EXPENSE_CATEGORY_MANAGE,
            SUMMARY_VIEW,
        ],
    },
    "supervisor": {
        "name": "Supervisor",
        "description": "Supervises cashiers at assigned branches.",
        "permissions": [
            ORG_VIEW,
            BRANCH_VIEW,
            REGISTER_VIEW,
            "accounts.device.view",
            "access_control.member.view",
            PRODUCT_VIEW,
            STOCK_VIEW,
            SALE_CREATE,
            SALE_VIEW,
            CONFLICT_VIEW,
            *TILL_CUSTOMERS,
            EXPENSE_RECORD,
            EXPENSE_VIEW,
            SUMMARY_VIEW,
        ],
    },
    "cashier": {
        "name": "Cashier",
        "description": "Processes sales at assigned registers.",
        "permissions": [
            ORG_VIEW,
            BRANCH_VIEW,
            REGISTER_VIEW,
            PRODUCT_VIEW,
            STOCK_VIEW,
            SALE_CREATE,
            SALE_VIEW,
            *TILL_CUSTOMERS,
        ],
    },
    "inventory_manager": {
        "name": "Inventory Manager",
        "description": "Manages products, prices and stock (purchasing arrives later).",
        "permissions": [
            ORG_VIEW,
            BRANCH_VIEW,
            REGISTER_VIEW,
            PRODUCT_VIEW,
            *PRODUCT_MANAGE,
            COST_VIEW,
            STOCK_VIEW,
            STOCK_ADJUST,
            SALE_VIEW,
            CONFLICT_VIEW,
            CONFLICT_RESOLVE,  # negative-stock items are theirs to sort out
        ],
    },
    "stock_clerk": {
        "name": "Stock Clerk",
        "description": "Counts and adjusts stock at assigned branches.",
        "permissions": [ORG_VIEW, BRANCH_VIEW, PRODUCT_VIEW, STOCK_VIEW, STOCK_ADJUST],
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
            PRODUCT_VIEW,
            COST_VIEW,
            STOCK_VIEW,
            SALE_VIEW,
            CONFLICT_VIEW,
            CUSTOMER_VIEW,
            EXPENSE_VIEW,
            SUMMARY_VIEW,
        ],
    },
    "auditor": {
        "name": "Auditor (read-only)",
        "description": "Read-only access to records and the audit log.",
        "permissions": ALL_VIEW,
    },
}
