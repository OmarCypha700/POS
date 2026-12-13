from django.contrib import admin, messages

from cc.registry.admin import InstallationAdmin
from cc.stafflog.admin import AuditedAdmin

from . import services
from .models import CheckIn, Licence, PlanTerms


class ReadOnlyAdmin(admin.ModelAdmin):
    def has_add_permission(self, request):
        return False

    def has_change_permission(self, request, obj=None):
        return False

    def has_delete_permission(self, request, obj=None):
        return False


@admin.register(PlanTerms)
class PlanTermsAdmin(AuditedAdmin):
    list_display = ("plan", "updated_at")

    def has_add_permission(self, request):
        return request.user.is_superuser

    def has_change_permission(self, request, obj=None):
        return request.user.is_superuser


@admin.register(Licence)
class LicenceAdmin(ReadOnlyAdmin):
    list_display = ("installation", "plan", "issued_at", "valid_until", "kid", "issued_by")
    list_filter = ("plan", "kid")
    search_fields = ("installation__slug", "licence_id")
    exclude = ("document",)


@admin.register(CheckIn)
class CheckInAdmin(ReadOnlyAdmin):
    list_display = (
        "installation",
        "received_at",
        "version",
        "health",
        "backup_age_hours",
        "drill_age_days",
        "drill_ok",
        "licence_state",
        "devices",
    )
    list_filter = ("health", "licence_state")
    search_fields = ("installation__slug",)


@admin.action(description="Issue a licence now")
def issue_now(modeladmin, request, queryset):
    for installation in queryset:
        try:
            licence = services.issue(installation, by=request.user, request=request)
        except services.LicenceError as exc:
            modeladmin.message_user(request, str(exc), messages.WARNING)
        else:
            modeladmin.message_user(request, f"Issued: {licence}.")


# Offered on the installations list. Added from here: registry sits below licensing and
# knows nothing of it.
issue_now.allowed_permissions = ("change",)
InstallationAdmin.actions = [*(InstallationAdmin.actions or []), issue_now]
