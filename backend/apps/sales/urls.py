from rest_framework.routers import SimpleRouter

from .api.views import SaleViewSet

router = SimpleRouter(trailing_slash=False)
router.register("sales", SaleViewSet, basename="sale")
urlpatterns = router.urls
