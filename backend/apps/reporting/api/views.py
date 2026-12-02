import uuid

from drf_spectacular.utils import OpenApiParameter, extend_schema, inline_serializer
from rest_framework import serializers
from rest_framework.response import Response
from rest_framework.views import APIView

from apps.platform_core.errors import NotFoundError
from apps.platform_core.policy import get_actor, scope_branch_ids

from .. import services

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
        if branch_id and branch_ids is not None and branch_id not in _as_uuids(branch_ids):
            raise NotFoundError("Branch not found.")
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
