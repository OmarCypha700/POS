from django import forms
from django.contrib import admin
from django.contrib.auth import login, logout
from django.shortcuts import redirect, render
from django.utils.http import url_has_allowed_host_and_scheme
from django.views.decorators.cache import never_cache
from django.views.decorators.csrf import csrf_protect
from django.views.decorators.debug import sensitive_post_parameters
from django.views.decorators.http import require_http_methods

from . import services

VERIFIED = "cc_code_verified"


class SignInForm(forms.Form):
    username = forms.CharField(max_length=150)
    password = forms.CharField(widget=forms.PasswordInput)
    code = forms.CharField(
        label="Code from your authenticator app",
        max_length=7,
        widget=forms.TextInput(attrs={"autocomplete": "one-time-code", "inputmode": "numeric"}),
    )


@sensitive_post_parameters("password", "code")
@csrf_protect
@never_cache
@require_http_methods(["GET", "POST"])
def sign_in(request):
    next_url = request.POST.get("next") or request.GET.get("next") or "/"
    if not url_has_allowed_host_and_scheme(next_url, {request.get_host()}, require_https=True):
        next_url = "/"
    form = SignInForm(request.POST or None)
    error = ""
    if request.method == "POST" and form.is_valid():
        result = services.sign_in(
            form.cleaned_data["username"],
            form.cleaned_data["password"],
            form.cleaned_data["code"],
            request=request,
        )
        if result.user is not None:
            login(request, result.user, backend="django.contrib.auth.backends.ModelBackend")
            request.session[VERIFIED] = True
            return redirect(next_url)
        error = (
            "Too many attempts. Try again in 15 minutes."
            if result.locked
            else "That name, password and code don't match."
        )
    elif request.method == "POST":
        error = "Fill in all three."
    context = {
        **admin.site.each_context(request),
        "title": "Sign in",
        "form": form,
        "error": error,
        "next": next_url,
    }
    return render(request, "staff/sign_in.html", context)


@require_http_methods(["POST"])
def sign_out(request):
    logout(request)
    return redirect("sign-in")


class RequireCodeMiddleware:
    """A session that did not come through the code check (any other way of logging in) is
    ended before it reaches a page."""

    def __init__(self, get_response):
        self.get_response = get_response

    def __call__(self, request):
        user = getattr(request, "user", None)
        if user is not None and user.is_authenticated and not request.session.get(VERIFIED):
            logout(request)
        return self.get_response(request)
