"""The single source for plan limits and feature gates (ADR-040).

Other modules call limit()/feature()/check_limit() and never hard-code plan values.
"""

from apps.platform_core.errors import EntitlementExceeded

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
        },
    },
}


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


def entitlements():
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
    """Raise EntitlementExceeded if adding one more would exceed the plan limit."""
    maximum = limit(key)
    if maximum is not None and current_count >= maximum:
        raise EntitlementExceeded(
            f"Your plan allows at most {maximum} for {key}.",
            extra={"entitlement": key, "limit": maximum},
        )
