"""Commands for the tenancy structure. Every change writes an audit event in the same
transaction, and plan limits are checked through the subscriptions module."""

from django.db import connection, transaction

from apps.audit import services as audit
from apps.platform_core.context import platform_scope
from apps.platform_core.errors import ConflictError, DomainError
from apps.subscriptions import licence
from apps.subscriptions import services as subscriptions

from .models import Branch, Organisation, Register, Tenant

ORGANISATION_FIELDS = [
    "legal_name",
    "trading_name",
    "tin",
    "phone",
    "receipt_footer",
    "use_shifts",
    "expiring_soon_days",
    "require_shift_for_cash",
    "vat_registered",
    "currency",
    "locale",
    "timezone",
    "rounding_rule",
    "business_type",
    "modules",
]
BRANCH_FIELDS = ["code", "name", "address", "timezone", "is_active"]
REGISTER_FIELDS = ["branch_id", "outlet_id", "code", "name", "is_active", "receipt_paper"]


def create_tenant(*, name, deployment_mode):
    with platform_scope():
        return Tenant.objects.create(name=name, deployment_mode=deployment_mode)


def tenant_count():
    with platform_scope():
        return Tenant.objects.count()


def get_tenant(tenant_id):
    with platform_scope():
        return Tenant.objects.get(pk=tenant_id)


class BusinessFrozen(DomainError):
    status_code = 423
    code = "tenant_write_frozen"


FROZEN_MESSAGE = (
    "The business is being moved to a new server, so nothing can be changed here just now."
)


class BusinessMoved(DomainError):
    status_code = 410
    code = "business_moved"

    def __init__(self, address):
        super().__init__(
            f"This business has moved. Open it at {address}", extra={"moved_to": address}
        )


def moved_to(tenant_id):
    """The new address of a business that has moved away, or ""."""
    return Tenant.objects.filter(pk=tenant_id).values_list("moved_to", flat=True).first() or ""


def status_for_write(tenant_id):
    """The business's status, for something about to change its data. On PostgreSQL the row
    is shared until the transaction ends, so a freeze waits for every write already under
    way (step 9.3); writers don't wait for each other. SQLite has one writer at a time."""
    if connection.vendor == "postgresql":
        with connection.cursor() as cursor:
            cursor.execute(
                "SELECT status FROM organisations_tenant WHERE id = %s FOR SHARE", [tenant_id]
            )
            row = cursor.fetchone()
        return row[0] if row else None
    return Tenant.objects.filter(pk=tenant_id).values_list("status", flat=True).first()


def require_writable(tenant_id):
    """Refuse a change to a business that is frozen for a move."""
    if status_for_write(tenant_id) == Tenant.Status.WRITE_FROZEN:
        raise BusinessFrozen(FROZEN_MESSAGE)


@transaction.atomic
def change_plan(tenant_id, code, *, asked_by, staff):
    """Move the business in context to another plan (step 9.5, doc 25 §5.6): for now by
    Alfa Calix staff, on the owner's request. Recorded in the business's own audit log."""
    require_writable(tenant_id)
    if licence.current().plan is not None:
        raise ConflictError(
            "This installation's licence decides the plan: change it in the control centre.",
            code="plan_licensed",
        )
    asked_by, staff = (asked_by or "").strip(), (staff or "").strip()
    if not asked_by or not staff:
        raise ConflictError("Say who asked for the change and which staff member makes it.")
    subscription = subscriptions.current_subscription()
    before = subscription.plan.code
    after = subscriptions.set_plan(code)
    if after == before:
        raise ConflictError(f"The business is already on {before}. Nothing changed.")
    audit.record(
        action="subscription.plan_changed",
        target_type="subscription",
        target_id=subscription.id,
        before={"plan": before},
        after={"plan": after, "asked_by": asked_by, "staff": staff},
    )
    return before, after


def primary_organisation():
    return Organisation.objects.order_by("created_at").first()


def shifts_on(org=None):
    """Do tills open and close shifts (step 4.1, doc 16 D3)? The owner's choice, else the
    plan's default."""
    from . import modules  # it reads this module

    return modules.is_on("shifts", org)


@transaction.atomic
def create_organisation(*, actor=None, **fields):
    org = Organisation.objects.create(**fields)
    audit.record(
        action="organisation.created",
        target_type="organisation",
        target_id=org.id,
        actor=actor,
        after=audit.snapshot(org, ORGANISATION_FIELDS),
    )
    return org


@transaction.atomic
def update_organisation(org, *, actor, **changes):
    before = audit.snapshot(org, ORGANISATION_FIELDS)
    for field, value in changes.items():
        setattr(org, field, value)
    org.save()
    audit.record(
        action="organisation.updated",
        target_type="organisation",
        target_id=org.id,
        actor=actor,
        before=before,
        after=audit.snapshot(org, ORGANISATION_FIELDS),
    )
    return org


@transaction.atomic
def set_two_step_for(org, codes, *, actor):
    """Who must use two-step sign-in (step 5.5). The caller checks the codes exist."""
    before = {"permissions": list(org.two_step_for or [])}
    org.two_step_for = sorted(set(codes))
    org.save(update_fields=["two_step_for", "updated_at"])
    audit.record(
        action="two_step.requirement_changed",
        target_type="organisation",
        target_id=org.id,
        actor=actor,
        before=before,
        after={"permissions": org.two_step_for},
    )
    return org


def _ensure_unique_branch_code(code, exclude_id=None):
    qs = Branch.objects.filter(code=code)
    if exclude_id:
        qs = qs.exclude(pk=exclude_id)
    if qs.exists():
        raise ConflictError(f"A branch with code '{code}' already exists.", code="duplicate_code")


@transaction.atomic
def create_branch(*, actor, organisation, code, name, address="", timezone=""):
    subscriptions.check_limit("limits.branches", Branch.objects.filter(is_active=True).count())
    _ensure_unique_branch_code(code)
    branch = Branch.objects.create(
        organisation=organisation, code=code, name=name, address=address, timezone=timezone
    )
    audit.record(
        action="branch.created",
        target_type="branch",
        target_id=branch.id,
        actor=actor,
        branch=branch,
        after=audit.snapshot(branch, BRANCH_FIELDS),
    )
    return branch


@transaction.atomic
def update_branch(branch, *, actor, **changes):
    if "code" in changes:
        _ensure_unique_branch_code(changes["code"], exclude_id=branch.id)
    if changes.get("is_active") and not branch.is_active:
        subscriptions.check_limit("limits.branches", Branch.objects.filter(is_active=True).count())
    before = audit.snapshot(branch, BRANCH_FIELDS)
    for field, value in changes.items():
        setattr(branch, field, value)
    branch.save()
    audit.record(
        action="branch.updated",
        target_type="branch",
        target_id=branch.id,
        actor=actor,
        branch=branch,
        before=before,
        after=audit.snapshot(branch, BRANCH_FIELDS),
    )
    return branch


def _ensure_unique_register_code(branch, code, exclude_id=None):
    qs = Register.objects.filter(branch=branch, code=code)
    if exclude_id:
        qs = qs.exclude(pk=exclude_id)
    if qs.exists():
        raise ConflictError(
            f"A register with code '{code}' already exists in this branch.", code="duplicate_code"
        )


@transaction.atomic
def create_register(
    *, actor, branch, code, name, outlet=None, receipt_paper=Register.ReceiptPaper.MM80
):
    subscriptions.check_limit("limits.registers", Register.objects.filter(is_active=True).count())
    _ensure_unique_register_code(branch, code)
    register = Register.objects.create(
        branch=branch, outlet=outlet, code=code, name=name, receipt_paper=receipt_paper
    )
    audit.record(
        action="register.created",
        target_type="register",
        target_id=register.id,
        actor=actor,
        branch=branch,
        after=audit.snapshot(register, REGISTER_FIELDS),
    )
    return register


@transaction.atomic
def update_register(register, *, actor, **changes):
    if "code" in changes:
        _ensure_unique_register_code(register.branch, changes["code"], exclude_id=register.id)
    if changes.get("is_active") and not register.is_active:
        subscriptions.check_limit(
            "limits.registers", Register.objects.filter(is_active=True).count()
        )
    before = audit.snapshot(register, REGISTER_FIELDS)
    for field, value in changes.items():
        setattr(register, field, value)
    register.save()
    audit.record(
        action="register.updated",
        target_type="register",
        target_id=register.id,
        actor=actor,
        branch=register.branch_id,
        before=before,
        after=audit.snapshot(register, REGISTER_FIELDS),
    )
    return register
