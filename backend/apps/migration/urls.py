from django.urls import path

from .api.views import DataExportView, MoveReportFileView, MoveReportView

urlpatterns = [
    path("data-export", DataExportView.as_view(), name="data-export"),
    path("move-report", MoveReportView.as_view(), name="move-report"),
    path("move-report/file", MoveReportFileView.as_view(), name="move-report-file"),
]
