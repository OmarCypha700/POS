import uuid
from datetime import timedelta

from django.http import HttpResponse
from drf_spectacular.types import OpenApiTypes
from drf_spectacular.utils import OpenApiParameter, extend_schema, inline_serializer
from rest_framework import serializers
from rest_framework.response import Response
from rest_framework.views import APIView

from apps.organisations import selectors as org_selectors
from apps.platform_core.errors import DomainError, NotFoundError
from apps.platform_core.policy import check, get_actor, scope_branch_ids

from .. import services
from ..payment_reports import PAYMENT_REPORTS
from ..reports import SALES_REPORTS, STOCK_REPORTS

PERMISSION = "reporting.summary.view"

_BY_METHOD = serializers.DictField(child=serializers.CharField())

SUMMARY = inline_serializer(
    "DailySummary",
    {
        "date": serializers.DateField(),
        "timezone": serializers.CharField(),
        "from": serializers.DateTimeField(),
        "to": serializers.DateTimeField(),
        "currency": serializers.CharField(),
        "branch": serializers.UUIDField(allow_null=True),
        "device": serializers.UUIDField(allow_null=True),
        "sales": inline_serializer(
            "SummarySales",
            {"count": serializers.IntegerField(), "total": serializers.CharField()},
        ),
        "takings": _BY_METHOD,
        "credit_given": serializers.CharField(),
        "debts_collected": inline_serializer(
            "SummaryDebts",
            {
                "count": serializers.IntegerField(),
                "total": serializers.CharField(),
                "by_method": _BY_METHOD,
            },
        ),
        "expenses": inline_serializer(
            "SummaryExpenses",
            {
                "count": serializers.IntegerField(),
                "total": serializers.CharField(),
                "by_method": _BY_METHOD,
            },
        ),
        "money_in": inline_serializer(
            "SummaryMoneyIn", {"total": serializers.CharField(), "by_method": _BY_METHOD}
        ),
        "cash_expected": serializers.CharField(),
        "gross_profit": inline_serializer(
            "SummaryProfit",
            {
                "amount": serializers.CharField(),
                "revenue_counted": serializers.CharField(),
                "lines_without_cost": serializers.IntegerField(),
                "estimate_partial": serializers.BooleanField(),
            },
        ),
    },
)


class SummaryQuery(serializers.Serializer):
    date = serializers.DateField(required=False)
    branch = serializers.UUIDField(required=False)
    device = serializers.UUIDField(required=False)


class DailySummaryView(APIView):
    """What came in and went out on one day, in the business's timezone (step 3.5): sales,
    takings by method, credit given, debts collected, expenses, cash expected in the drawer
    (opening cash not included) and an estimated gross profit from current cost prices.
    MoMo, card and bank amounts are recorded, not verified. Members limited to branches see
    only those branches."""

    required_permissions = {"GET": PERMISSION}

    @extend_schema(
        parameters=[
            OpenApiParameter("date", str, description="YYYY-MM-DD; default today (business)"),
            OpenApiParameter("branch", str),
            OpenApiParameter("device", str),
        ],
        responses=SUMMARY,
    )
    def get(self, request):
        query = SummaryQuery(data=request.query_params)
        query.is_valid(raise_exception=True)
        params = query.validated_data
        branch_ids = scope_branch_ids(get_actor(request), PERMISSION)
        branch_id = params.get("branch")
        _check_branch(branch_id, branch_ids)
        return Response(
            services.daily_summary(
                day=params.get("date") or services.business_today(),
                branch_ids=branch_ids,
                branch_id=branch_id,
                device_id=params.get("device"),
            )
        )


def _as_uuids(ids):
    return {i if isinstance(i, uuid.UUID) else uuid.UUID(str(i)) for i in ids}


def _check_branch(branch_id, branch_ids):
    """A branch asked for must be one of this business's and, for a member limited to
    branches, one of theirs; otherwise it is not found (step 4.10 review)."""
    if not branch_id:
        return
    if not org_selectors.branch_exists(branch_id) or (
        branch_ids is not None and branch_id not in _as_uuids(branch_ids)
    ):
        raise NotFoundError("Branch not found.")


USAGE = inline_serializer(
    "PlanUsage",
    {
        "plan_code": serializers.CharField(),
        "plan_name": serializers.CharField(),
        "items": inline_serializer(
            "PlanUsageItem",
            {
                "key": serializers.CharField(),
                "used": serializers.IntegerField(),
                "limit": serializers.IntegerField(allow_null=True),
            },
            many=True,
        ),
    },
)


class PlanUsageView(APIView):
    """How much of each plan limit is used, e.g. products 12 of 300 (step 3.6). For display
    only; every limit is enforced where the record is created."""

    required_permissions = {"GET": "subscriptions.subscription.view"}

    @extend_schema(responses=USAGE)
    def get(self, request):
        return Response(services.plan_usage())


# ---------------------------------------------------------------- core reports (step 4.9)

_CELLS = serializers.DictField(child=serializers.JSONField(allow_null=True))

REPORT = inline_serializer(
    "Report",
    {
        "report": serializers.CharField(),
        "title": serializers.CharField(),
        "from": serializers.DateField(),
        "to": serializers.DateField(),
        "timezone": serializers.CharField(),
        "currency": serializers.CharField(),
        "branch": serializers.UUIDField(allow_null=True),
        "columns": inline_serializer(
            "ReportColumn",
            {
                "key": serializers.CharField(),
                "label": serializers.CharField(),
                "kind": serializers.ChoiceField(["text", "money", "quantity", "count", "datetime"]),
            },
            many=True,
        ),
        "rows": serializers.ListField(child=_CELLS),
        "totals": _CELLS,
        "notes": serializers.ListField(child=serializers.CharField()),
    },
)


class ReportQuery(serializers.Serializer):
    date_from = serializers.DateField(required=False)
    date_to = serializers.DateField(required=False)
    branch = serializers.UUIDField(required=False)
    download = serializers.ChoiceField(["csv"], required=False)


class _ReportView(APIView):
    permission = None
    reports = None

    @classmethod
    def report_keys(cls):
        return list(cls.reports)

    def get(self, request, key):
        if key not in self.reports:
            raise NotFoundError("No such report.")
        given = {
            "date_from": request.query_params.get("from"),
            "date_to": request.query_params.get("to"),
            "branch": request.query_params.get("branch"),
            "download": request.query_params.get("download"),
        }
        query = ReportQuery(data={k: v for k, v in given.items() if v not in (None, "")})
        query.is_valid(raise_exception=True)
        params = query.validated_data
        actor = get_actor(request)
        branch_ids = scope_branch_ids(actor, self.permission)
        branch_id = params.get("branch")
        _check_branch(branch_id, branch_ids)
        today = services.business_today()
        report = services.run_report(
            catalogue_of_reports=self.reports,
            key=key,
            date_from=params.get("date_from") or params.get("date_to") or today,
            date_to=params.get("date_to") or params.get("date_from") or today,
            branch_ids=branch_ids,
            branch_id=branch_id,
            show_cost=check(actor, "catalogue.cost.view"),
        )
        if params.get("download") != "csv":
            return Response(report)
        name = f"{report['report']}_{report['from']}_{report['to']}.csv"
        response = HttpResponse(
            "\ufeff" + services.report_csv(report), content_type="text/csv; charset=utf-8"
        )
        response["Content-Disposition"] = f'attachment; filename="{name}"'
        return response


_REPORT_PARAMS = [
    OpenApiParameter("from", str, description="YYYY-MM-DD; default today (business time)"),
    OpenApiParameter("to", str, description="YYYY-MM-DD, at most 366 days after `from`"),
    OpenApiParameter("branch", str),
    OpenApiParameter("download", str, enum=["csv"], description="csv: the same table as a file"),
]


MIX = inline_serializer(
    "PaymentMix",
    {
        "from": serializers.DateField(),
        "to": serializers.DateField(),
        "currency": serializers.CharField(),
        "total": serializers.CharField(allow_null=True),
        "lines": inline_serializer(
            "PaymentMixLine",
            {
                "provider": serializers.CharField(allow_blank=True),
                "method": serializers.CharField(),
                "label": serializers.CharField(),
                "payments": serializers.IntegerField(),
                "amount": serializers.CharField(allow_null=True),
                "share_percent": serializers.CharField(),
                "schedule": serializers.UUIDField(allow_null=True),
            },
            many=True,
        ),
    },
)


class PaymentMixView(APIView):
    """How customers paid over the last `days` days (step 6.7), as shares of the money taken,
    with the fee schedule that applies today: where the pricing assistant's mix starts. The
    whole business, since prices are the same everywhere."""

    required_permissions = {"GET": "pricing.recommendation.run"}

    @extend_schema(
        parameters=[OpenApiParameter("days", int, description="7 to 366; default 30")],
        responses=MIX,
    )
    def get(self, request):
        try:
            days = int(request.query_params.get("days") or 30)
        except ValueError:
            days = 0
        if not 7 <= days <= 366:
            raise DomainError("Choose from 7 to 366 days.", code="validation_error")
        today = services.business_today()
        return Response(
            services.payment_mix(date_from=today - timedelta(days=days - 1), date_to=today)
        )


class SalesReportView(_ReportView):
    """Sales by product, category, staff member, till and day; payment methods; discounts;
    voids and returns; shifts (step 4.9). Each total is the sum of its rows; `download=csv`
    gives the same table. Members limited to branches see only those branches; profit and
    cost columns need catalogue.cost.view."""

    required_permissions = {"GET": "reporting.sales.view"}
    permission = "reporting.sales.view"
    reports = SALES_REPORTS

    @extend_schema(
        parameters=[
            OpenApiParameter("key", str, OpenApiParameter.PATH, enum=list(SALES_REPORTS)),
            *_REPORT_PARAMS,
        ],
        responses={200: REPORT, (200, "text/csv"): OpenApiTypes.STR},
    )
    def get(self, request, key):
        return super().get(request, key)


class StockReportView(_ReportView):
    """Stock on hand (now, with value at cost) and stock movements in a period (step 4.9)."""

    required_permissions = {"GET": "reporting.stock.view"}
    permission = "reporting.stock.view"
    reports = STOCK_REPORTS

    @extend_schema(
        parameters=[
            OpenApiParameter("key", str, OpenApiParameter.PATH, enum=list(STOCK_REPORTS)),
            *_REPORT_PARAMS,
        ],
        responses={200: REPORT, (200, "text/csv"): OpenApiTypes.STR},
    )
    def get(self, request, key):
        return super().get(request, key)


class PaymentReportView(_ReportView):
    """The Payments page (step 6.5, doc 21 §5.5): payments confirmed by the provider, recorded
    payments not confirmed, paid but not used, still waiting, settlements and their
    differences. Same tables and CSV as the other reports. Settlements need access to the
    whole business."""

    required_permissions = {"GET": "payments.reconciliation.view"}
    permission = "payments.reconciliation.view"
    reports = PAYMENT_REPORTS

    @extend_schema(
        parameters=[
            OpenApiParameter("key", str, OpenApiParameter.PATH, enum=list(PAYMENT_REPORTS)),
            *_REPORT_PARAMS,
        ],
        responses={200: REPORT, (200, "text/csv"): OpenApiTypes.STR},
    )
    def get(self, request, key):
        return super().get(request, key)
