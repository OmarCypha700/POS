from django.urls import path
from rest_framework.routers import SimpleRouter

from .api.views import (
    ApprovalRequestViewSet,
    ApprovePinView,
    DiscountLimitDetailView,
    DiscountLimitListView,
    MyPinView,
    OfflineKeyListView,
    OfflineKeyRevokeView,
    PolicyDetailView,
    PolicyListView,
)

router = SimpleRouter(trailing_slash=False)
router.register("approvals/requests", ApprovalRequestViewSet, basename="approval-request")
urlpatterns = [
    path("approvals/policies", PolicyListView.as_view(), name="approval-policies"),
    path(
        "approvals/policies/<str:action_code>",
        PolicyDetailView.as_view(),
        name="approval-policy-detail",
    ),
    path("approvals/discount-limits", DiscountLimitListView.as_view(), name="discount-limits"),
    path(
        "approvals/discount-limits/<uuid:role_id>",
        DiscountLimitDetailView.as_view(),
        name="discount-limit-detail",
    ),
    path("approvals/my-pin", MyPinView.as_view(), name="approval-my-pin"),
    path("approvals/offline-keys", OfflineKeyListView.as_view(), name="approval-offline-keys"),
    path(
        "approvals/offline-keys/<uuid:pk>/revoke",
        OfflineKeyRevokeView.as_view(),
        name="approval-offline-key-revoke",
    ),
    path(
        "approvals/requests/<uuid:pk>/approve-with-pin",
        ApprovePinView.as_view(),
        name="approval-request-approve-with-pin",
    ),
    *router.urls,
]
