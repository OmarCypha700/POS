from django.utils.dateparse import parse_datetime
from drf_spectacular.utils import OpenApiParameter, extend_schema
from rest_framework import mixins, serializers, viewsets

from apps.platform_core.policy import get_actor, scope_branch_ids

from .. import services
from ..models import CashMovement, DrawerOpening, Shift


class CashMovementSerializer(serializers.ModelSerializer):
    recorded_by = serializers.CharField(
        source="membership.user.display_name", default=None, read_only=True
    )

    class Meta:
        model = CashMovement
        fields = ["id", "kind", "amount", "currency", "reason", "recorded_by", "occurred_at"]
        read_only_fields = fields


class DrawerOpeningSerializer(serializers.ModelSerializer):
    opened_by = serializers.CharField(
        source="membership.user.display_name", default=None, read_only=True
    )

    class Meta:
        model = DrawerOpening
        fields = ["id", "reason", "sale_id", "note", "opened_by", "occurred_at"]
        read_only_fields = fields


class ShiftSerializer(serializers.ModelSerializer):
    register_code = serializers.CharField(source="register.code", read_only=True)
    register_name = serializers.CharField(source="register.name", read_only=True)
    branch_name = serializers.CharField(source="branch.name", read_only=True)
    opened_by_name = serializers.CharField(
        source="opened_by.user.display_name", default=None, read_only=True
    )
    closed_by_name = serializers.CharField(
        source="closed_by.user.display_name", default=None, read_only=True
    )

    class Meta:
        model = Shift
        fields = [
            "id",
            "status",
            "branch",
            "branch_name",
            "register",
            "register_code",
            "register_name",
            "device",
            "currency",
            "opened_by",
            "opened_by_name",
            "opening_float",
            "opened_at",
            "closed_by",
            "closed_by_name",
            "closed_at",
            "counted_cash",
            "expected_cash",
            "client_expected_cash",
            "difference",
            "close_note",
        ]
        read_only_fields = fields


class ShiftDetailSerializer(ShiftSerializer):
    figures = serializers.SerializerMethodField(
        help_text="Cash-expected breakdown: as worked out at close, or live while open."
    )
    movements = CashMovementSerializer(many=True, read_only=True)
    drawer_openings = DrawerOpeningSerializer(many=True, read_only=True)

    class Meta(ShiftSerializer.Meta):
        fields = [*ShiftSerializer.Meta.fields, "figures", "movements", "drawer_openings"]
        read_only_fields = fields

    def get_figures(self, shift) -> dict:
        if shift.status == Shift.Status.CLOSED and shift.breakdown:
            return shift.breakdown
        return services.shift_figures(shift)


FILTERS = [
    OpenApiParameter("status", str, enum=list(Shift.Status.values)),
    OpenApiParameter("branch", str),
    OpenApiParameter("register", str),
    OpenApiParameter("from", str, description="opened_at >= this ISO date-time"),
    OpenApiParameter("to", str, description="opened_at < this ISO date-time"),
]


class ShiftViewSet(mixins.ListModelMixin, mixins.RetrieveModelMixin, viewsets.GenericViewSet):
    """Till shifts, newest first (step 4.1). Opened and closed on the till through sync push,
    so they work offline; this API is for managers to look at them."""

    serializer_class = ShiftSerializer
    isolation_model = Shift
    pagination_ordering = "-opened_at"
    required_permissions = {
        "list": "cash_management.shift.view",
        "retrieve": "cash_management.shift.view",
    }

    def get_serializer_class(self):
        return ShiftDetailSerializer if self.action == "retrieve" else ShiftSerializer

    def get_queryset(self):
        if getattr(self, "swagger_fake_view", False):
            return Shift.all_tenants.none()
        qs = Shift.objects.select_related(
            "register", "branch", "opened_by__user", "closed_by__user"
        )
        if self.action == "retrieve":
            qs = qs.prefetch_related(
                "movements__membership__user", "drawer_openings__membership__user"
            )
        branches = scope_branch_ids(get_actor(self.request), "cash_management.shift.view")
        if branches is not None:
            qs = qs.filter(branch_id__in=branches)
        params = self.request.query_params
        if params.get("status"):
            qs = qs.filter(status=params["status"])
        if params.get("branch"):
            qs = qs.filter(branch_id=params["branch"])
        if params.get("register"):
            qs = qs.filter(register_id=params["register"])
        for param, lookup in (("from", "opened_at__gte"), ("to", "opened_at__lt")):
            if params.get(param):
                when = parse_datetime(params[param])
                if when is None:
                    raise serializers.ValidationError({param: "Use an ISO date-time."})
                qs = qs.filter(**{lookup: when})
        return qs

    @extend_schema(parameters=FILTERS)
    def list(self, request, *args, **kwargs):
        return super().list(request, *args, **kwargs)
