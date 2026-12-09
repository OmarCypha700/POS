from django.contrib import admin

from .models import StaffEvent
from .services import record


@admin.register(StaffEvent)
class StaffEventAdmin(admin.ModelAdmin):
    """Read-only: the log can be searched, never edited."""

    list_display = ("seq", "at", "actor", "action", "object_label", "reason", "ip")
    list_filter = ("action",)
    search_fields = ("actor", "object_label", "object_id", "reason")
    ordering = ("-seq",)

    def has_add_permission(self, request):
        return False

    def has_change_permission(self, request, obj=None):
        return False

    def has_delete_permission(self, request, obj=None):
        return False


class AuditedAdmin(admin.ModelAdmin):
    """Every add, change and delete made through the admin is written to the staff log, with
    the names (not values) of the fields changed. Deletion is off by default: records are
    switched to another state instead."""

    def save_model(self, request, obj, form, change):
        super().save_model(request, obj, form, change)
        action = f"{obj._meta.model_name}.{'changed' if change else 'added'}"
        record(request.user, action, obj=obj, fields=form.changed_data, request=request)

    def has_delete_permission(self, request, obj=None):
        return False
