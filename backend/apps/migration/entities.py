"""What a migration package holds (doc 06 §10, format 1.0).

Every kind of record is listed here with its fields spelled out, so the file format is a
documented, versioned contract and not whatever the models happen to look like. A test fails
when a model gains a field that is neither exported nor deliberately left out, and when a
tenant-owned model is neither exported nor excluded; nothing is dropped silently.

Files are imported in `order`. Foreign keys are UUIDs; within the import transaction the
database checks them at commit, so order matters only for readability.
"""

from dataclasses import dataclass, field

FORMAT = "acpos-migration"
FORMAT_VERSION = "1.0"

_COMMON = ["id", "created_at", "updated_at", "tenant_id"]


@dataclass(frozen=True)
class Entity:
    order: int
    name: str  # e.g. "sales.sale"; also the file name
    model: str  # app_label.ModelName
    fields: list
    # Fields left out on purpose, with the reason (shown in the manifest).
    excluded: dict = field(default_factory=dict)
    # Fields exported by a stable key instead of an id that differs between installations:
    # {field attname: (exported name, related model field)}.
    by_key: dict = field(default_factory=dict)
    # How rows of this tenant are found when the model has no tenant column.
    tenant_path: str = "tenant_id"

    @property
    def file(self):
        return f"data/{self.order:04d}_{self.name.replace('.', '_')}.jsonl"


ENTITIES = [
    Entity(
        10,
        "organisations.tenant",
        "organisations.Tenant",
        ["id", "created_at", "updated_at", "name", "status", "deployment_mode"],
        tenant_path="id",
    ),
    Entity(
        20,
        "organisations.organisation",
        "organisations.Organisation",
        [
            *_COMMON,
            "legal_name",
            "trading_name",
            "tin",
            "vat_registered",
            "phone",
            "receipt_footer",
            "currency",
            "locale",
            "timezone",
            "rounding_rule",
        ],
    ),
    Entity(
        30,
        "organisations.branch",
        "organisations.Branch",
        [*_COMMON, "organisation_id", "code", "name", "address", "timezone", "is_active"],
    ),
    Entity(
        40,
        "organisations.outlet",
        "organisations.Outlet",
        [*_COMMON, "branch_id", "name", "is_active"],
    ),
    Entity(
        50,
        "organisations.register",
        "organisations.Register",
        [*_COMMON, "branch_id", "outlet_id", "code", "name", "is_active"],
    ),
    Entity(
        100,
        "accounts.user",
        "accounts.User",
        [
            "id",
            "created_at",
            "updated_at",
            "email",
            "phone",
            "display_name",
            "is_active",
            "last_login",
        ],
        excluded={
            "password": "secret: people set a new password on the new system",
            "is_platform_staff": "platform role, never moved with a business",
        },
        tenant_path="memberships__tenant_id",
    ),
    Entity(
        110,
        "accounts.membership",
        "accounts.Membership",
        [*_COMMON, "user_id", "organisation_id", "status", "invited_by_id"],
        excluded={"pin_hash": "secret: PINs are set again"},
    ),
    Entity(
        120,
        "accounts.device",
        "accounts.Device",
        [
            *_COMMON,
            "installation_id",
            "register_id",
            "platform",
            "label",
            "status",
            "schema_version",
            "app_version",
            "last_seen_at",
            "signing_public_key",
            "registered_by_id",
            "revoked_at",
        ],
    ),
    Entity(
        150,
        "access_control.role",
        "access_control.Role",
        [
            *_COMMON,
            "name",
            "description",
            "template_code",
            "is_system",
            "grants_all",
            "template_permissions_offered",
        ],
    ),
    Entity(
        160,
        "access_control.role_permission",
        "access_control.RolePermission",
        ["id", "role_id", "permission_id", "conditions"],
        tenant_path="role__tenant_id",
    ),
    Entity(
        170,
        "access_control.scope_assignment",
        "access_control.ScopeAssignment",
        [*_COMMON, "membership_id", "role_id", "scope_type", "scope_ids"],
    ),
    Entity(
        200,
        "subscriptions.tenant_subscription",
        "subscriptions.TenantSubscription",
        [*_COMMON, "status", "period_start", "period_end", "overrides"],
        by_key={"plan_id": ("plan_code", "code")},
    ),
    Entity(
        300,
        "catalogue.category",
        "catalogue.Category",
        [*_COMMON, "server_version", "name", "sort_order", "is_active"],
    ),
    Entity(
        310,
        "catalogue.product",
        "catalogue.Product",
        [
            *_COMMON,
            "server_version",
            "name",
            "category_id",
            "description",
            "unit",
            "track_stock",
            "is_active",
        ],
    ),
    Entity(
        320,
        "catalogue.variant",
        "catalogue.Variant",
        [
            *_COMMON,
            "server_version",
            "product_id",
            "name",
            "sku",
            "is_default",
            "is_active",
            "cost_price",
            "current_price_id",
        ],
    ),
    Entity(
        330,
        "catalogue.price_version",
        "catalogue.PriceVersion",
        [
            *_COMMON,
            "server_version",
            "variant_id",
            "amount",
            "currency",
            "effective_from",
            "created_by_membership_id",
        ],
    ),
    Entity(
        340,
        "catalogue.barcode",
        "catalogue.Barcode",
        [*_COMMON, "server_version", "variant_id", "code", "is_active"],
    ),
    Entity(
        400,
        "inventory.stock_movement",
        "inventory.StockMovement",
        [
            *_COMMON,
            "variant_id",
            "branch_id",
            "qty_delta",
            "reason",
            "source_type",
            "source_id",
            "unit_cost",
            "note",
            "actor_membership_id",
            "occurred_at",
            "balance_after",
            "seq",
        ],
    ),
    Entity(
        410,
        "inventory.stock_level",
        "inventory.StockLevel",
        [*_COMMON, "server_version", "variant_id", "branch_id", "on_hand"],
    ),
    Entity(
        500,
        "customers.customer",
        "customers.Customer",
        [
            *_COMMON,
            "server_version",
            "name",
            "phone",
            "credit_limit",
            "is_active",
            "balance",
            "details_version",
            "created_on_device_id",
            "created_by_membership_id",
        ],
    ),
    Entity(
        510,
        "customers.ledger_entry",
        "customers.CustomerLedgerEntry",
        [
            *_COMMON,
            "customer_id",
            "seq",
            "kind",
            "amount",
            "balance_after",
            "currency",
            "sale_id",
            "payment_id",
            "receipt_no",
            "method",
            "reference",
            "verification",
            "branch_id",
            "register_id",
            "device_id",
            "membership_id",
            "occurred_at",
            "recorded_at",
        ],
    ),
    Entity(
        550,
        "expenses.category",
        "expenses.ExpenseCategory",
        [*_COMMON, "server_version", "name", "sort_order", "is_active"],
    ),
    Entity(
        560,
        "expenses.expense",
        "expenses.Expense",
        [
            *_COMMON,
            "category_id",
            "amount",
            "currency",
            "method",
            "reference",
            "verification",
            "note",
            "branch_id",
            "register_id",
            "device_id",
            "membership_id",
            "occurred_at",
            "recorded_at",
        ],
    ),
    Entity(
        600,
        "sync.batch",
        "sync.SyncBatch",
        [*_COMMON, "device_id", "client_batch_id", "received_at", "event_count", "summary"],
    ),
    Entity(
        610,
        "sync.inbox_event",
        "sync.InboxEvent",
        [
            *_COMMON,
            "device_id",
            "membership_id",
            "batch_id",
            "idempotency_key",
            "event_id",
            "type",
            "schema_version",
            "device_seq",
            "payload",
            "status",
            "error_code",
            "error_detail",
            "result",
            "received_at",
            "processed_at",
        ],
    ),
    Entity(
        620,
        "sync.device_state",
        "sync.DeviceSyncState",
        [
            *_COMMON,
            "device_id",
            "highest_seq",
            "missing_seqs",
            "gap_overflow",
            "client_schema_version",
            "last_push_at",
            "last_pull_at",
            "last_pull_cursor",
        ],
    ),
    Entity(
        700,
        "sales.sale",
        "sales.Sale",
        [
            *_COMMON,
            "branch_id",
            "register_id",
            "device_id",
            "membership_id",
            "receipt_no",
            "device_seq",
            "status",
            "currency",
            "subtotal",
            "total",
            "tendered_total",
            "change_total",
            "client_totals",
            "device_created_at",
            "server_received_at",
            "inbox_event_id",
            "customer_id",
            "fiscal_no",
            "fiscal_status",
        ],
    ),
    Entity(
        710,
        "sales.sale_line",
        "sales.SaleLine",
        [
            *_COMMON,
            "sale_id",
            "line_no",
            "variant_id",
            "product_name",
            "quantity",
            "unit_price",
            "price_version_id",
            "line_total",
        ],
    ),
    Entity(
        720,
        "sales.sale_tender",
        "sales.SaleTender",
        [*_COMMON, "sale_id", "method", "amount", "change", "reference", "verification"],
    ),
    Entity(
        800,
        "sync.conflict",
        "sync.ConflictRecord",
        [
            *_COMMON,
            "branch_id",
            "type",
            "severity",
            "status",
            "inbox_event_id",
            "sale_id",
            "variant_id",
            "details",
            "resolution_note",
            "resolved_by_membership_id",
            "resolved_at",
        ],
    ),
    Entity(
        900,
        "audit.event",
        "audit.AuditEvent",
        [
            *_COMMON,
            "seq",
            "occurred_at",
            "action",
            "target_type",
            "target_id",
            "actor_membership_id",
            "device_id",
            "branch_id",
            "approval_request_id",
            "before",
            "after",
            "reason",
            "correlation_id",
            "prev_hash",
            "hash",
        ],
    ),
]

# Tenant-owned models that are not exported, and why.
EXCLUDED_MODELS = {
    "accounts.DeviceToken": "secret sign-in tokens: devices sign in again on the new system",
    "audit.AuditChainHead": "rebuilt on import from the last audit event",
}

# Shared by every business on an installation; the destination has its own copy.
PLATFORM_MODELS = {
    "access_control.Permission",
    "subscriptions.Plan",
    "subscriptions.Entitlement",
    "platform_core.ChangeCounter",
}

BY_NAME = {e.name: e for e in ENTITIES}
