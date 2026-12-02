from django.db import migrations

from apps.platform_core.db import append_only_operation


class Migration(migrations.Migration):
    """The stock ledger is append-only (ADR-032): the database refuses UPDATE and DELETE."""

    dependencies = [("inventory", "0001_initial")]

    operations = [append_only_operation("inventory_stockmovement")]
