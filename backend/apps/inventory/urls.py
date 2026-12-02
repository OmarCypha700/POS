from django.urls import path
from rest_framework.routers import SimpleRouter

from .api.views import StockAdjustmentView, StockLevelViewSet, StockMovementViewSet

router = SimpleRouter(trailing_slash=False)
router.register("stock-levels", StockLevelViewSet, basename="stock-level")
router.register("stock-movements", StockMovementViewSet, basename="stock-movement")

urlpatterns = [
    path("stock-adjustments", StockAdjustmentView.as_view(), name="stock-adjustment"),
    *router.urls,
]
