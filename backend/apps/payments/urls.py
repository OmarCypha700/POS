from django.urls import path
from rest_framework.routers import SimpleRouter

from .api.views import (
    PaymentAttemptViewSet,
    PaymentWebhookView,
    ProviderAccountViewSet,
    ProviderRefundViewSet,
    SettlementFetchView,
)

router = SimpleRouter(trailing_slash=False)
router.register("payment-accounts", ProviderAccountViewSet, basename="payment-account")
router.register("payment-attempts", PaymentAttemptViewSet, basename="payment-attempt")
router.register("payment-refunds", ProviderRefundViewSet, basename="payment-refund")
urlpatterns = [
    *router.urls,
    path(
        "payment-settlements/fetch", SettlementFetchView.as_view(), name="payment-settlements-fetch"
    ),
    path(
        "payments/webhooks/<str:provider>/<uuid:account_id>",
        PaymentWebhookView.as_view(),
        name="payment-webhook",
    ),
]
