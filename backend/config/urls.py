from django.conf import settings
from django.urls import include, path, re_path

from apps.onboarding.api.connect import ConnectView, ShopCertificateView
from apps.platform_core.views import HealthView, ReadyView

api_v1 = [
    path("", include("apps.onboarding.urls")),
    path("", include("apps.accounts.urls")),
    path("", include("apps.organisations.urls")),
    path("", include("apps.access_control.urls")),
    path("", include("apps.audit.urls")),
    path("", include("apps.subscriptions.urls")),
    path("", include("apps.approvals.urls")),
    path("", include("apps.catalogue.urls")),
    path("", include("apps.inventory.urls")),
    path("", include("apps.customers.urls")),
    path("", include("apps.expenses.urls")),
    path("", include("apps.purchasing.urls")),
    path("", include("apps.reporting.urls")),
    path("", include("apps.cash_management.urls")),
    path("", include("apps.migration.urls")),
    path("", include("apps.sales.urls")),
    path("", include("apps.payments.urls")),
    path("", include("apps.pricing.urls")),
    path("", include("apps.labels.urls")),
    path("", include("apps.sync.urls")),
]

urlpatterns = [
    path("healthz", HealthView.as_view(), name="healthz"),
    path("readyz", ReadyView.as_view(), name="readyz"),
    path("api/v1/", include(api_v1)),
    # Local servers only (step 4B.2): how a till comes to trust the shop's HTTPS.
    path("connect/", ConnectView.as_view(), name="connect"),
    path("connect/shop-ca.crt", ShopCertificateView.as_view(), name="connect-certificate"),
]

handler404 = "config.errors.not_found"
handler500 = "config.errors.server_error"

if getattr(settings, "FRONTEND_DIST", None):
    # Demo hosting: browser paths that are not exported files (API paths keep JSON 404s).
    from .frontend import frontend_fallback

    urlpatterns.append(re_path(r"^(?!api/)(?P<path>.*)$", frontend_fallback))
