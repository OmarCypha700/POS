from django.urls import path
from rest_framework.routers import SimpleRouter

from .api.views import (
    StockAdjustmentView,
    StockLevelViewSet,
    StockMovementViewSet,
    StocktakeViewSet,
    StockTransferViewSet,
)

router = SimpleRouter(trailing_slash=False)
router.register("stock-levels", StockLevelViewSet, basename="stock-level")
router.register("stock-movements", StockMovementViewSet, basename="stock-movement")
router.register("stock-transfers", StockTransferViewSet, basename="stock-transfer")
router.register("stocktakes", StocktakeViewSet, basename="stocktake")

urlpatterns = [
    path("stock-adjustments", StockAdjustmentView.as_view(), name="stock-adjustment"),
    *router.urls,
]
