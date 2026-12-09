from django.db import migrations

from apps.platform_core.db import append_only_operation


class Migration(migrations.Migration):
    """Cash movements are append-only (ADR-032): the database refuses UPDATE and DELETE."""

    dependencies = [("cash_management", "0001_initial")]

    operations = [append_only_operation("cash_management_cashmovement")]
