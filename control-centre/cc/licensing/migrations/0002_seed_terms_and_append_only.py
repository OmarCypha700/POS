"""Plan terms to start from: the POS's own seed values (backend/apps/subscriptions/services.py,
step 8.4). They are PLACEHOLDERS until the product owner sets the real ones; an admin can
change them on the Plan terms page, and every licence then carries the new values."""

from django.db import migrations

from cc.core.db import append_only_operation

SEED = {
    "free_mobile": {
        "limits.branches": 1,
        "limits.registers": 1,
        "limits.staff": 2,
        "limits.devices": 2,
        "limits.products": 300,
        "limits.customers": 200,
        "features.cloud_sync": True,
        "defaults.shifts_on": False,
    },
    "paid_mobile": {
        "limits.branches": 1,
        "limits.registers": 3,
        "limits.staff": 5,
        "limits.devices": 5,
        "limits.products": 2000,
        "limits.customers": 5000,
        "features.cloud_sync": True,
        "features.labels": True,
        "defaults.shifts_on": False,
    },
    "business": {
        "limits.branches": 5,
        "limits.registers": 20,
        "limits.staff": 50,
        "limits.devices": 50,
        "limits.products": 20000,
        "limits.customers": None,
        "features.cloud_sync": True,
        "features.labels": True,
        "defaults.shifts_on": True,
        "features.payments_gateway": True,
    },
    "enterprise": {
        "limits.branches": None,
        "limits.registers": None,
        "limits.staff": None,
        "limits.devices": None,
        "limits.products": None,
        "limits.customers": None,
        "features.cloud_sync": True,
        "features.labels": True,
        "defaults.shifts_on": True,
        "features.payments_gateway": True,
    },
}


def seed(apps, schema_editor):
    PlanTerms = apps.get_model("licensing", "PlanTerms")
    for plan, entitlements in SEED.items():
        PlanTerms.objects.get_or_create(plan=plan, defaults={"entitlements": entitlements})


class Migration(migrations.Migration):
    dependencies = [("licensing", "0001_initial")]

    operations = [
        migrations.RunPython(seed, migrations.RunPython.noop),
        append_only_operation("licensing_licence"),
    ]
