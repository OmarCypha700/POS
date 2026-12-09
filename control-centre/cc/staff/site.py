from django.contrib import admin
from django.shortcuts import redirect
from django.urls import reverse
from django.utils.http import urlencode


class ControlCentreSite(admin.AdminSite):
    site_header = "Alfa Calix Control Centre"
    site_title = "Control Centre"
    index_title = "Customers and installations"

    def has_permission(self, request):
        from .views import VERIFIED

        return super().has_permission(request) and bool(request.session.get(VERIFIED))

    def login(self, request, extra_context=None):
        """The admin's own login (password only) is never used: send people to ours."""
        next_url = request.GET.get("next") or reverse("admin:index")
        return redirect(f"{reverse('sign-in')}?{urlencode({'next': next_url})}")
