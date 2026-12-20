from django.urls import path
from rest_framework.routers import SimpleRouter

from .api.views import (
    ItemExportView,
    ItemImportView,
    StockAdjustmentView,
    StockBatchViewSet,
    StockLevelViewSet,
    StockMovementViewSet,
    StocktakeViewSet,
    StockTransferViewSet,
)

router = SimpleRouter(trailing_slash=False)
router.register("stock-batches", StockBatchViewSet, basename="stock-batch")
router.register("stock-levels", StockLevelViewSet, basename="stock-level")
router.register("stock-movements", StockMovementViewSet, basename="stock-movement")
router.register("stock-transfers", StockTransferViewSet, basename="stock-transfer")
router.register("stocktakes", StocktakeViewSet, basename="stocktake")

urlpatterns = [
    path("item-exports", ItemExportView.as_view(), name="item-export"),
    path("item-imports", ItemImportView.as_view(), name="item-import"),
    path("stock-adjustments", StockAdjustmentView.as_view(), name="stock-adjustment"),
    *router.urls,
]
