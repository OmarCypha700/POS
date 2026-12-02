from django.db import migrations

from apps.platform_core.db import append_only_operation


class Migration(migrations.Migration):
    """Reject UPDATE and DELETE on audit events at the database level (ADR-041)."""

    dependencies = [("audit", "0001_initial")]

    operations = [append_only_operation("audit_auditevent")]
