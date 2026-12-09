from django.contrib import admin
from django.contrib.auth import get_user_model
from django.contrib.auth.models import Group

from cc.stafflog.admin import AuditedAdmin

User = get_user_model()

for model in (User, Group):
    if admin.site.is_registered(model):
        admin.site.unregister(model)


@admin.register(User)
class StaffAdmin(AuditedAdmin):
    """Staff are added on the server with `add_staff` (it sets up their code). Here an admin can
    change names and switch an account off; nobody is ever deleted, so the log stays whole."""

    list_display = ("username", "first_name", "last_name", "email", "is_active", "is_superuser")
    fields = ("username", "first_name", "last_name", "email", "is_active", "last_login", "groups")
    readonly_fields = ("username", "last_login", "groups")
    search_fields = ("username", "email", "first_name", "last_name")

    def has_add_permission(self, request):
        return False

    def has_change_permission(self, request, obj=None):
        return request.user.is_superuser

    def has_view_permission(self, request, obj=None):
        return request.user.is_superuser

    def has_module_permission(self, request):
        return request.user.is_superuser
