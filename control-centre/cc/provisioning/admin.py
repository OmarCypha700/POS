from django.contrib import admin

from .models import Removal


@admin.register(Removal)
class RemovalAdmin(admin.ModelAdmin):
    """Read-only: removals are asked for and confirmed with `manage.py removal`, where each
    step needs a fresh code."""

    list_display = ("installation", "state", "requested_by", "requested_at", "confirmed_by")
    list_filter = ("state",)
    search_fields = ("installation__slug",)
    list_select_related = ("installation", "requested_by", "confirmed_by")

    def has_add_permission(self, request):
        return False

    def has_change_permission(self, request, obj=None):
        return False

    def has_delete_permission(self, request, obj=None):
        return False
