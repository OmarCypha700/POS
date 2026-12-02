from django.urls import path

from .api.views import DailySummaryView, PlanUsageView

urlpatterns = [
    path("reports/daily-summary", DailySummaryView.as_view(), name="daily-summary"),
    path("reports/plan-usage", PlanUsageView.as_view(), name="plan-usage"),
]
