from django.contrib import admin

from cc.stafflog.admin import AuditedAdmin
from cc.stafflog.services import record

from .models import Customer, Installation, SupportNote, Vps


class NoteInline(admin.TabularInline):
    model = SupportNote
    fields = ("created_at", "author", "installation", "body")
    readonly_fields = ("created_at", "author", "installation", "body")
    extra = 0
    can_delete = False
    show_change_link = False

    def has_add_permission(self, request, obj=None):
        return False  # added from the Support notes page, so each one is logged


class InstallationInline(admin.TabularInline):
    model = Installation
    fields = ("slug", "domain", "deployment", "vps", "plan", "version", "state")
    readonly_fields = fields
    extra = 0
    can_delete = False
    show_change_link = True

    def has_add_permission(self, request, obj=None):
        return False


@admin.register(Customer)
class CustomerAdmin(AuditedAdmin):
    list_display = ("name", "contact_name", "contact_email", "country", "status", "created_at")
    list_filter = ("status", "country")
    search_fields = ("name", "contact_name", "contact_email", "contact_phone")
    inlines = [InstallationInline, NoteInline]


@admin.register(Vps)
class VpsAdmin(AuditedAdmin):
    list_display = ("name", "provider", "region", "ipv4", "cpus", "memory_mb", "state", "used")
    list_filter = ("state", "provider", "region")
    search_fields = ("name", "ipv4", "ssh_host")

    @admin.display(description="Installations")
    def used(self, obj):
        return obj.installations.exclude(state=Installation.State.REMOVED).count()


@admin.register(Installation)
class InstallationAdmin(AuditedAdmin):
    list_display = ("slug", "customer", "deployment", "vps", "plan", "version", "state")
    list_filter = ("state", "deployment", "plan", "vps")
    search_fields = ("slug", "domain", "customer__name", "installation_id")
    readonly_fields = ("installation_id", "left_at", "hold_until", "created_at", "updated_at")
    autocomplete_fields = ("customer",)
    list_select_related = ("customer", "vps")

    def get_readonly_fields(self, request, obj=None):
        fixed = list(self.readonly_fields)
        if obj is not None:
            # The address and slug name containers, files and certificates; changing them is a
            # move, done by a job, not by editing.
            fixed += ["slug", "domain", "deployment"]
        if obj is not None and obj.state == Installation.State.REMOVED:
            fixed += ["customer", "vps", "plan", "version", "state"]
        return fixed

    def formfield_for_foreignkey(self, db_field, request, **kwargs):
        if db_field.name == "vps":
            kwargs["queryset"] = Vps.objects.exclude(state=Vps.State.RETIRED)
        return super().formfield_for_foreignkey(db_field, request, **kwargs)


@admin.register(SupportNote)
class SupportNoteAdmin(admin.ModelAdmin):
    list_display = ("created_at", "customer", "installation", "author", "short")
    list_filter = ("author",)
    search_fields = ("customer__name", "body", "author")
    autocomplete_fields = ("customer",)
    fields = ("customer", "installation", "body")

    @admin.display(description="Note")
    def short(self, obj):
        return obj.body[:80]

    def get_readonly_fields(self, request, obj=None):
        return ("customer", "installation", "body", "author") if obj else ()

    def get_fields(self, request, obj=None):
        return ("customer", "installation", "author", "body") if obj else self.fields

    def save_model(self, request, obj, form, change):
        if change:
            return
        obj.author = request.user.get_username()
        obj.save()
        record(request.user, "supportnote.added", obj=obj.customer, request=request)

    def has_change_permission(self, request, obj=None):
        return False

    def has_delete_permission(self, request, obj=None):
        return False
