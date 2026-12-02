"""Doc 13 D3: products limit 300 on Free Mobile (was 100) and 2,000 on Paid Mobile (was 1,000).

Only values still at the old seed value change; a value the owner has edited is kept.
"""

from django.db import migrations

CHANGES = [("free_mobile", 100, 300), ("paid_mobile", 1000, 2000)]


def forward(apps, schema_editor):
    Entitlement = apps.get_model("subscriptions", "Entitlement")
    for plan_code, old, new in CHANGES:
        Entitlement.objects.filter(
            plan__code=plan_code, key="limits.products", value=old
        ).update(value=new)


def backward(apps, schema_editor):
    Entitlement = apps.get_model("subscriptions", "Entitlement")
    for plan_code, old, new in CHANGES:
        Entitlement.objects.filter(
            plan__code=plan_code, key="limits.products", value=new
        ).update(value=old)


class Migration(migrations.Migration):
    dependencies = [("subscriptions", "0001_initial")]

    operations = [migrations.RunPython(forward, backward)]
