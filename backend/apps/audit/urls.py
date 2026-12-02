from rest_framework.routers import SimpleRouter

from .api.views import AuditEventViewSet

router = SimpleRouter(trailing_slash=False)
router.register("audit-events", AuditEventViewSet, basename="audit-event")
urlpatterns = router.urls
