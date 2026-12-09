from django import forms
from django.contrib import admin
from django.urls import path, reverse
from django.utils.html import format_html

from cc.stafflog.admin import AuditedAdmin

from . import views
from .models import Secret


class SecretForm(forms.ModelForm):
    value = forms.CharField(
        widget=forms.PasswordInput(render_value=False),
        required=False,
        strip=False,
        help_text="Write-only. Leave empty to keep the current value.",
    )

    class Meta:
        model = Secret
        fields = ("installation", "name")

    def clean(self):
        data = super().clean()
        if self.instance.pk is None and not data.get("value"):
            self.add_error("value", "A new secret needs a value.")
        return data

    def save(self, commit=True):
        if self.cleaned_data.get("value"):
            self.instance.set_value(self.cleaned_data["value"])
        return super().save(commit)


@admin.register(Secret)
class SecretAdmin(AuditedAdmin):
    form = SecretForm
    list_display = ("installation", "name", "key_id", "updated_at", "show")
    list_filter = ("name",)
    search_fields = ("installation__slug",)
    autocomplete_fields = ("installation",)
    list_select_related = ("installation",)
    readonly_fields = ("key_id", "updated_at")

    def get_readonly_fields(self, request, obj=None):
        # Which installation and which secret never change; only the value does.
        return (*self.readonly_fields, "installation", "name") if obj else self.readonly_fields

    @admin.display(description="")
    def show(self, obj):
        return format_html(
            '<a href="{}">Show…</a>', reverse("admin:vault_secret_reveal", args=[obj.pk])
        )

    def get_urls(self):
        return [
            path(
                "<int:pk>/reveal/",
                self.admin_site.admin_view(views.reveal),
                name="vault_secret_reveal",
            ),
            *super().get_urls(),
        ]
