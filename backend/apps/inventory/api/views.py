from drf_spectacular.utils import OpenApiParameter, extend_schema
from rest_framework import mixins, serializers, status, viewsets
from rest_framework.exceptions import PermissionDenied
from rest_framework.response import Response
from rest_framework.views import APIView

from apps.catalogue.models import Variant
from apps.organisations.models import Branch
from apps.platform_core.fields import ScopedPrimaryKeyRelatedField
from apps.platform_core.policy import check, get_actor, scope_branch_ids

from .. import services
from ..models import StockLevel, StockMovement

QTY = {"max_digits": 14, "decimal_places": 3}


class StockLevelSerializer(serializers.ModelSerializer):
    product_id = serializers.UUIDField(source="variant.product_id", read_only=True)
    product_name = serializers.CharField(source="variant.product.name", read_only=True)

    class Meta:
        model = StockLevel
        fields = [
            "id",
            "variant",
            "product_id",
            "product_name",
            "branch",
            "on_hand",
            "server_version",
            "updated_at",
        ]
        read_only_fields = fields


class StockMovementSerializer(serializers.ModelSerializer):
    unit_cost = serializers.SerializerMethodField()

    class Meta:
        model = StockMovement
        fields = [
            "id",
            "variant",
            "branch",
            "qty_delta",
            "balance_after",
            "reason",
            "source_type",
            "source_id",
            "unit_cost",
            "note",
            "actor_membership_id",
            "occurred_at",
        ]
        read_only_fields = fields

    def get_unit_cost(self, obj) -> str | None:
        if not self.context.get("show_cost") or obj.unit_cost is None:
            return None
        return str(obj.unit_cost)


class _BranchScopedViewSet(
    mixins.ListModelMixin, mixins.RetrieveModelMixin, viewsets.GenericViewSet
):
    isolation_model = None
    view_permission = "inventory.stock.view"

    def get_queryset(self):
        if getattr(self, "swagger_fake_view", False):
            return self.isolation_model.all_tenants.none()
        qs = self.isolation_model.objects.select_related("variant__product")
        branches = scope_branch_ids(get_actor(self.request), self.view_permission)
        if branches is not None:
            qs = qs.filter(branch_id__in=branches)
        params = self.request.query_params
        for param, field in (
            ("branch", "branch_id"),
            ("variant", "variant_id"),
            ("product", "variant__product_id"),
        ):
            if params.get(param):
                qs = qs.filter(**{field: params[param]})
        return qs

    @extend_schema(
        parameters=[
            OpenApiParameter("branch", str),
            OpenApiParameter("variant", str),
            OpenApiParameter("product", str),
        ]
    )
    def list(self, request, *args, **kwargs):
        return super().list(request, *args, **kwargs)


class StockLevelViewSet(_BranchScopedViewSet):
    serializer_class = StockLevelSerializer
    isolation_model = StockLevel
    pagination_ordering = "-updated_at"
    required_permissions = {"list": "inventory.stock.view", "retrieve": "inventory.stock.view"}


class StockMovementViewSet(_BranchScopedViewSet):
    serializer_class = StockMovementSerializer
    isolation_model = StockMovement
    pagination_ordering = "-seq"
    required_permissions = {"list": "inventory.stock.view", "retrieve": "inventory.stock.view"}

    def get_serializer_context(self):
        show = check(get_actor(self.request), "catalogue.cost.view")
        return {**super().get_serializer_context(), "show_cost": show}


class StockAdjustmentSerializer(serializers.Serializer):
    variant = ScopedPrimaryKeyRelatedField(Variant)
    branch = ScopedPrimaryKeyRelatedField(Branch)
    quantity_change = serializers.DecimalField(required=False, allow_null=True, **QTY)
    counted_quantity = serializers.DecimalField(required=False, allow_null=True, **QTY)
    note = serializers.CharField(required=False, allow_blank=True, max_length=300)


class StockAdjustmentResultSerializer(serializers.Serializer):
    movement = StockMovementSerializer()
    level = StockLevelSerializer()


class StockAdjustmentView(APIView):
    """Adjust stock by a change or a physical count. A product's first entry at a branch is
    recorded as its opening stock."""

    required_permissions = {"POST": "inventory.stock.adjust"}

    @extend_schema(
        request=StockAdjustmentSerializer, responses={201: StockAdjustmentResultSerializer}
    )
    def post(self, request):
        data = StockAdjustmentSerializer(data=request.data)
        data.is_valid(raise_exception=True)
        values = data.validated_data
        actor = get_actor(request)
        if not check(actor, "inventory.stock.adjust", branch_id=values["branch"].id):
            raise PermissionDenied("You cannot adjust stock at this branch.")
        movement, level = services.adjust_stock(actor=actor, **values)
        context = {"show_cost": check(actor, "catalogue.cost.view")}
        return Response(
            {
                "movement": StockMovementSerializer(movement, context=context).data,
                "level": StockLevelSerializer(level).data,
            },
            status=status.HTTP_201_CREATED,
        )
