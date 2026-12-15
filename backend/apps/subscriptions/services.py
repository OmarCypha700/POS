"""The single source for plan limits and feature gates (ADR-040).

Other modules call limit()/feature()/check_limit() and never hard-code plan values.
"""

from apps.platform_core.errors import ConflictError, EntitlementExceeded

from .models import Entitlement, Plan, TenantSubscription

DEFAULT_PLAN_CODE = "free_mobile"

# Seed values. These are PLACEHOLDERS for development; the product owner sets the real
# values, which then live in the database and can be changed without a code release.
SEED_PLANS = {
    "free_mobile": {
        "name": "Free Mobile POS",
        "entitlements": {
            "limits.branches": 1,
            "limits.registers": 1,
            "limits.staff": 2,
            "limits.devices": 2,
            "limits.products": 300,  # doc 13 D3 (was 100)
            "limits.customers": 200,  # doc 13 D3 (placeholder)
            "features.cloud_sync": True,
            "defaults.shifts_on": False,  # doc 16 D3: do tills use shifts by default?
        },
    },
    "paid_mobile": {
        "name": "Paid Mobile POS",
        "entitlements": {
            "limits.branches": 1,
            "limits.registers": 3,
            "limits.staff": 5,
            "limits.devices": 5,
            "limits.products": 2000,  # doc 13 D3 (was 1000)
            "limits.customers": 5000,  # doc 13 D3 (placeholder)
            "features.cloud_sync": True,
            "features.labels": True,  # doc 22 D7-10 (step 7.1)
            "defaults.shifts_on": False,  # doc 16 D3: do tills use shifts by default?
        },
    },
    "business": {
        "name": "Business POS",
        "entitlements": {
            "limits.branches": 5,
            "limits.registers": 20,
            "limits.staff": 50,
            "limits.devices": 50,
            "limits.products": 20000,
            "limits.customers": None,  # doc 13 D3 (placeholder)
            "features.cloud_sync": True,
            "features.labels": True,  # doc 22 D7-10 (step 7.1)
            "defaults.shifts_on": True,  # doc 16 D3: do tills use shifts by default?
            "features.payments_gateway": True,  # doc 21 D6-4 (step 6.1)
        },
    },
    "enterprise": {
        "name": "Enterprise POS",
        "entitlements": {
            "limits.branches": None,
            "limits.registers": None,
            "limits.staff": None,
            "limits.devices": None,
            "limits.products": None,
            "limits.customers": None,
            "features.cloud_sync": True,
            "features.labels": True,  # doc 22 D7-10 (step 7.1)
            "defaults.shifts_on": True,  # doc 16 D3: do tills use shifts by default?
            "features.payments_gateway": True,  # doc 21 D6-4 (step 6.1)
        },
    },
}


def first_plan_with(key):
    """The name of the smallest plan that grants the feature `key`, or None."""
    for code in SEED_PLANS:  # listed smallest first
        granted = Entitlement.objects.filter(plan__code=code, key=key).select_related("plan")
        for entitlement in granted:
            if entitlement.value is True:
                return entitlement.plan.name
    return None


def seed_plans():
    """Create missing plans and entitlements. Never overwrites edited values."""
    for code, spec in SEED_PLANS.items():
        plan, _ = Plan.objects.get_or_create(code=code, defaults={"name": spec["name"]})
        for key, value in spec["entitlements"].items():
            Entitlement.objects.get_or_create(plan=plan, key=key, defaults={"value": value})


def subscribe(plan_code=DEFAULT_PLAN_CODE):
    """Create the subscription for the tenant in context."""
    plan = Plan.objects.get(code=plan_code)
    return TenantSubscription.objects.create(plan=plan)


def current_subscription():
    return TenantSubscription.objects.select_related("plan").get()


def set_plan(code):
    """Put the business in context on `code`, unless a licence decides this installation's
    plan. Returns the plan it is on. Nothing is deleted when the new plan is smaller: limits
    are only checked when something is added."""
    from . import licence

    licensed = licence.current().plan
    if licensed is not None:
        if code != licensed:
            raise ConflictError(
                f"This installation's licence decides the plan: {licensed}.",
                code="plan_licensed",
            )
        return licensed
    plan = Plan.objects.filter(code=code).first()
    if plan is None:
        raise ConflictError(f"Unknown plan: {code}", code="unknown_plan")
    subscription = current_subscription()
    if subscription.plan_id != plan.pk:
        subscription.plan = plan
        subscription.save(update_fields=["plan", "updated_at"])
    return plan.code


def plan_in_force():
    """The plan the business runs on: its licence's where one is in force, else its own."""
    from . import licence

    found = licence.current()
    if found.plan is not None:
        return Plan.objects.filter(code=found.plan).first() or Plan(
            code=found.plan, name=found.plan
        )
    return current_subscription().plan


def entitlements():
    """The plan's values. Where a licence is in force (local servers and dedicated
    installations, ADR-057) they come from it, even after it runs out: an expired licence
    pauses admin changes, it never shrinks what a business already has."""
    from . import licence

    found = licence.current()
    if found.entitlements is not None:
        return dict(found.entitlements)
    sub = current_subscription()
    values = {e.key: e.value for e in sub.plan.entitlements.all()}
    values.update(sub.overrides or {})
    return values


def limit(key):
    """Integer limit, or None for unlimited. A missing key means the feature is not granted."""
    values = entitlements()
    if key not in values:
        return 0
    return values[key]


def feature(key):
    return bool(entitlements().get(key, False))


def check_limit(key, current_count):
    """Raise EntitlementExceeded if adding one more would exceed the plan limit, or
    LicencePaused if adding staff, a branch or a till is paused by an expired licence."""
    from . import licence

    if key in licence.ADMIN_LIMITS:
        licence.require_admin_allowed()
    maximum = limit(key)
    if maximum is not None and current_count >= maximum:
        raise EntitlementExceeded(
            f"Your plan allows at most {maximum} for {key}.",
            extra={"entitlement": key, "limit": maximum},
        )
