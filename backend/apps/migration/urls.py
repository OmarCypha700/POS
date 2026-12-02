from django.urls import path

from .api.views import DataExportView

urlpatterns = [path("data-export", DataExportView.as_view(), name="data-export")]
