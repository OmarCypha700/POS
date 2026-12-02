from django.db import migrations

from apps.platform_core.db import append_only_operation


class Migration(migrations.Migration):
    """Price versions are immutable (ADR-032): the database refuses UPDATE and DELETE."""

    dependencies = [("catalogue", "0001_initial")]

    operations = [append_only_operation("catalogue_priceversion")]
