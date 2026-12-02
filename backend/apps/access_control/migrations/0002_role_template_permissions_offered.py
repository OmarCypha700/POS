from django.db import migrations, models


def mark_current_permissions_offered(apps, schema_editor):
    """Existing tenant copies: treat what each role holds now as already offered, so the
    post-migrate template sync only adds permissions that are genuinely new."""
    Role = apps.get_model("access_control", "Role")
    RolePermission = apps.get_model("access_control", "RolePermission")
    for role in Role.objects.filter(tenant__isnull=False).exclude(template_code=""):
        codes = RolePermission.objects.filter(role=role).values_list("permission_id", flat=True)
        role.template_permissions_offered = sorted(codes)
        role.save(update_fields=["template_permissions_offered"])


class Migration(migrations.Migration):
    dependencies = [
        ("access_control", "0001_initial"),
    ]

    operations = [
        migrations.AddField(
            model_name="role",
            name="template_permissions_offered",
            field=models.JSONField(blank=True, default=list),
        ),
        migrations.RunPython(mark_current_permissions_offered, migrations.RunPython.noop),
    ]
