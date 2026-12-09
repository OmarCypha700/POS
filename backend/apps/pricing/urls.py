from rest_framework.routers import SimpleRouter

from .api.views import FeeScheduleViewSet, PriceRunViewSet

router = SimpleRouter(trailing_slash=False)
router.register("fee-schedules", FeeScheduleViewSet, basename="fee-schedule")
router.register("price-runs", PriceRunViewSet, basename="price-run")
urlpatterns = router.urls
