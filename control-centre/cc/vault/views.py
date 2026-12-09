from django import forms
from django.contrib import admin
from django.core.exceptions import PermissionDenied
from django.db import transaction
from django.shortcuts import get_object_or_404
from django.template.response import TemplateResponse
from django.views.decorators.cache import never_cache
from django.views.decorators.debug import sensitive_post_parameters, sensitive_variables

from cc.staff.services import use_fresh_code
from cc.stafflog.services import record

from .models import Secret


class RevealForm(forms.Form):
    code = forms.CharField(label="A new code from your authenticator app", max_length=7)
    reason = forms.CharField(
        label="Why you need it", max_length=300, min_length=10, widget=forms.Textarea
    )


@sensitive_variables("value")
@sensitive_post_parameters("code")
@never_cache
def reveal(request, pk):
    """Show one secret once: a fresh code (not the sign-in one) and a reason are required,
    and the showing is logged. The page is never cached."""
    if not request.user.has_perm("vault.reveal_secret"):
        raise PermissionDenied
    secret = get_object_or_404(Secret.objects.select_related("installation"), pk=pk)
    form = RevealForm(request.POST or None)
    value = None
    if request.method == "POST" and form.is_valid():
        with transaction.atomic():
            if not use_fresh_code(request.user, form.cleaned_data["code"]):
                form.add_error("code", "That code doesn't match, or it was already used.")
            else:
                value = secret.value()
                record(
                    request.user,
                    "secret.shown",
                    obj=secret,
                    reason=form.cleaned_data["reason"],
                    request=request,
                )
    context = {
        **admin.site.each_context(request),
        "title": f"Show {secret}",
        "secret": secret,
        "form": form,
        "value": value,
        "opts": Secret._meta,
    }
    return TemplateResponse(request, "vault/reveal.html", context)
