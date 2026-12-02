from django.db import migrations, models

from apps.platform_core.db import reapply_append_only_operation


class Migration(migrations.Migration):
    """Strict ledger order: `seq` from the global change counter. Existing development rows
    (if any) get 0; the stock ledger was introduced in the same unreleased step.

    AddField rebuilds the table on SQLite, dropping its append-only triggers, so they are
    re-applied at the end.
    """

    dependencies = [("inventory", "0002_append_only_triggers")]

    operations = [
        migrations.AddField(
            model_name="stockmovement",
            name="seq",
            field=models.PositiveBigIntegerField(db_index=True, default=0, editable=False),
            preserve_default=False,
        ),
        reapply_append_only_operation("inventory_stockmovement"),
    ]
