from django.db import migrations

from cc.core.db import append_only_operation


class Migration(migrations.Migration):
    dependencies = [("registry", "0001_initial")]

    operations = [append_only_operation("registry_supportnote")]
