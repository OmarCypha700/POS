from django.db.models import Count, Sum
from django.utils.dateparse import parse_datetime
from drf_spectacular.utils import OpenApiParameter, extend_schema, inline_serializer
from rest_framework import mixins, serializers, status, viewsets
from rest_framework.decorators import action
from rest_framework.response import Response

from apps.platform_core.money import format_money
from apps.platform_core.policy import get_actor, scope_branch_ids

from .. import services
from ..models import Expense, ExpenseCategory


class ExpenseCategorySerializer(serializers.ModelSerializer):
    class Meta:
        model = ExpenseCategory
        fields = ["id", "name", "sort_order", "is_active", "server_version"]
        read_only_fields = ["id", "server_version"]
        extra_kwargs = {"sort_order": {"required": False}, "is_active": {"required": False}}
        validators = []  # name uniqueness is checked case-insensitively by the service


class ExpenseCategoryViewSet(
    mixins.ListModelMixin,
    mixins.RetrieveModelMixin,
    mixins.CreateModelMixin,
    mixins.UpdateModelMixin,
    viewsets.GenericViewSet,
):
    """Expense categories (step 3.4). Archive with is_active=false; never deleted. Devices
    receive them through sync pull, so recording an expense works offline."""

    serializer_class = ExpenseCategorySerializer
    isolation_model = ExpenseCategory
    pagination_ordering = "sort_order"
    http_method_names = ["get", "post", "patch", "head", "options"]
    required_permissions = {
        "list": "expenses.expense.view",
        "retrieve": "expenses.expense.view",
        "create": "expenses.category.manage",
        "partial_update": "expenses.category.manage",
    }

    def get_queryset(self):
        if getattr(self, "swagger_fake_view", False):
            return ExpenseCategory.all_tenants.none()
        qs = ExpenseCategory.objects.all()
        if self.request.query_params.get("active") in ("true", "false"):
            qs = qs.filter(is_active=self.request.query_params["active"] == "true")
        return qs

    @extend_schema(parameters=[OpenApiParameter("active", bool)])
    def list(self, request, *args, **kwargs):
        return super().list(request, *args, **kwargs)

    def create(self, request):
        data = ExpenseCategorySerializer(data=request.data)
        data.is_valid(raise_exception=True)
        category = services.create_category(actor=get_actor(request), **data.validated_data)
        return Response(ExpenseCategorySerializer(category).data, status=status.HTTP_201_CREATED)

    def partial_update(self, request, pk=None):
        category = self.get_object()
        data = ExpenseCategorySerializer(category, data=request.data, partial=True)
        data.is_valid(raise_exception=True)
        services.update_category(category, actor=get_actor(request), **data.validated_data)
        return Response(ExpenseCategorySerializer(category).data)


class ExpenseSerializer(serializers.ModelSerializer):
    category_name = serializers.CharField(source="category.name", default=None, read_only=True)
    recorded_by = serializers.CharField(
        source="membership.user.display_name", default=None, read_only=True
    )

    class Meta:
        model = Expense
        fields = [
            "id",
            "category",
            "category_name",
            "amount",
            "currency",
            "method",
            "reference",
            "verification",
            "note",
            "branch",
            "register",
            "membership",
            "recorded_by",
            "occurred_at",
            "recorded_at",
        ]
        read_only_fields = fields


FILTERS = [
    OpenApiParameter("from", str, description="occurred_at >= this ISO date-time"),
    OpenApiParameter("to", str, description="occurred_at < this ISO date-time"),
    OpenApiParameter("branch", str),
    OpenApiParameter("category", str, description="Category id, or `none`"),
    OpenApiParameter("method", str, enum=list(services.METHODS)),
]


class ExpenseViewSet(mixins.ListModelMixin, mixins.RetrieveModelMixin, viewsets.GenericViewSet):
    """Expenses, newest first (step 3.4). Expenses are recorded through sync push, so they
    work offline, and are never edited. Business-wide expenses (recorded on a device that is
    not a till) are visible only to members not limited to particular branches."""

    serializer_class = ExpenseSerializer
    isolation_model = Expense
    pagination_ordering = "-occurred_at"
    required_permissions = {
        "list": "expenses.expense.view",
        "retrieve": "expenses.expense.view",
        "totals": "expenses.expense.view",
    }

    def get_queryset(self):
        if getattr(self, "swagger_fake_view", False):
            return Expense.all_tenants.none()
        qs = Expense.objects.select_related("category", "membership__user")
        branches = scope_branch_ids(get_actor(self.request), "expenses.expense.view")
        if branches is not None:
            qs = qs.filter(branch_id__in=branches)
        params = self.request.query_params
        for param, lookup in (("from", "occurred_at__gte"), ("to", "occurred_at__lt")):
            if params.get(param):
                when = parse_datetime(params[param])
                if when is None:
                    raise serializers.ValidationError({param: "Use an ISO date-time."})
                qs = qs.filter(**{lookup: when})
        if params.get("branch"):
            qs = qs.filter(branch_id=params["branch"])
        if params.get("category") == "none":
            qs = qs.filter(category__isnull=True)
        elif params.get("category"):
            qs = qs.filter(category_id=params["category"])
        if params.get("method"):
            qs = qs.filter(method=params["method"])
        return qs

    @extend_schema(parameters=FILTERS)
    def list(self, request, *args, **kwargs):
        return super().list(request, *args, **kwargs)

    @extend_schema(
        parameters=FILTERS,
        responses=inline_serializer(
            "ExpenseTotals",
            {
                "count": serializers.IntegerField(),
                "total": serializers.CharField(),
                "by_method": serializers.DictField(child=serializers.CharField()),
            },
        ),
    )
    @action(detail=False, methods=["get"])
    def totals(self, request):
        """Count and total of the expenses matching the same filters as the list."""
        qs = self.get_queryset()
        currency = services.business_currency()
        overall = qs.aggregate(count=Count("id"), total=Sum("amount"))
        by_method = {
            row["method"]: format_money(row["total"], currency)
            for row in qs.order_by().values("method").annotate(total=Sum("amount"))
        }
        return Response(
            {
                "count": overall["count"],
                "total": format_money(overall["total"] or 0, currency),
                "by_method": by_method,
            }
        )
