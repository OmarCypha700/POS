from rest_framework.routers import SimpleRouter

from .api.views import ShiftViewSet

router = SimpleRouter(trailing_slash=False)
router.register("shifts", ShiftViewSet, basename="shift")
urlpatterns = router.urls
