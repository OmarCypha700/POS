from django.db import migrations

from apps.platform_core.db import append_only_operation


class Migration(migrations.Migration):
    dependencies = [
        ("labels", "0001_initial"),
    ]

    operations = [
        append_only_operation("labels_labeltemplateversion"),
        append_only_operation("labels_labelprintjob"),
        append_only_operation("labels_labelprintline"),
        append_only_operation("labels_labelmarkeddone"),
    ]
