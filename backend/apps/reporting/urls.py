from django.urls import path

from .api.views import (
    DailySummaryView,
    PaymentMixView,
    PaymentReportView,
    PlanUsageView,
    SalesReportView,
    StockReportView,
)

urlpatterns = [
    path("reports/daily-summary", DailySummaryView.as_view(), name="daily-summary"),
    path("reports/plan-usage", PlanUsageView.as_view(), name="plan-usage"),
    path("reports/sales/<str:key>", SalesReportView.as_view(), name="sales-report"),
    path("reports/stock/<str:key>", StockReportView.as_view(), name="stock-report"),
    path("reports/payment-mix", PaymentMixView.as_view(), name="payment-mix"),
    path("reports/payments/<str:key>", PaymentReportView.as_view(), name="payment-report"),
]
