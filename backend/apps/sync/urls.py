from django.urls import path
from rest_framework.routers import SimpleRouter

from .api.views import BootstrapView, ConflictViewSet, PullView, PushView, StatusView

router = SimpleRouter(trailing_slash=False)
router.register("conflicts", ConflictViewSet, basename="conflict")

urlpatterns = [
    path("sync/push", PushView.as_view(), name="sync-push"),
    path("sync/pull", PullView.as_view(), name="sync-pull"),
    path("sync/bootstrap", BootstrapView.as_view(), name="sync-bootstrap"),
    path("sync/status", StatusView.as_view(), name="sync-status"),
    *router.urls,
]
