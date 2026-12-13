from django.db import migrations

from apps.platform_core.db import replace_trigger_function


class Migration(migrations.Migration):
    """Step 9.5: the append-only triggers let a whole business be removed, by the tables'
    owner only (platform_core.db)."""

    dependencies = [("platform_core", "0001_initial")]

    operations = [
        migrations.RunPython(
            lambda apps, se: replace_trigger_function(se), migrations.RunPython.noop
        )
    ]
