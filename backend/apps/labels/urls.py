from django.urls import path
from rest_framework.routers import SimpleRouter

from .api.views import LabelPrintJobViewSet, LabelStatusView, LabelTemplateViewSet, MarkDoneView

router = SimpleRouter(trailing_slash=False)
router.register("label-templates", LabelTemplateViewSet, basename="label-template")
router.register("label-print-jobs", LabelPrintJobViewSet, basename="label-print-job")
urlpatterns = [
    path("label-status", LabelStatusView.as_view(), name="label-status"),
    path("label-status/mark-done", MarkDoneView.as_view(), name="label-status-mark-done"),
    *router.urls,
]
