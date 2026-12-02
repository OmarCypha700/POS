from django.db.models import Q
from drf_spectacular.utils import OpenApiParameter, extend_schema
from rest_framework import mixins, serializers, viewsets

from apps.platform_core.policy import get_actor, scope_targets

from ..models import Sale, SaleLine, SaleTender


class SaleLineSerializer(serializers.ModelSerializer):
    class Meta:
        model = SaleLine
        fields = [
            "id",
            "line_no",
            "variant",
            "product_name",
            "quantity",
            "unit_price",
            "price_version",
            "line_total",
        ]
        read_only_fields = fields


class SaleTenderSerializer(serializers.ModelSerializer):
    class Meta:
        model = SaleTender
        fields = ["id", "method", "amount", "change", "reference", "verification"]
        read_only_fields = fields


class SaleSerializer(serializers.ModelSerializer):
    lines = SaleLineSerializer(many=True, read_only=True)
    tenders = SaleTenderSerializer(many=True, read_only=True)

    class Meta:
        model = Sale
        fields = [
            "id",
            "receipt_no",
            "status",
            "branch",
            "register",
            "device",
            "membership",
            "device_seq",
            "currency",
            "subtotal",
            "total",
            "tendered_total",
            "change_total",
            "device_created_at",
            "server_received_at",
            "lines",
            "tenders",
        ]
        read_only_fields = fields


class SaleViewSet(mixins.ListModelMixin, mixins.RetrieveModelMixin, viewsets.GenericViewSet):
    """Sales as recorded on the server. Writes arrive only through sync push."""

    serializer_class = SaleSerializer
    isolation_model = Sale
    pagination_ordering = "-server_received_at"
    required_permissions = {"list": "sales.sale.view", "retrieve": "sales.sale.view"}

    def get_queryset(self):
        if getattr(self, "swagger_fake_view", False):
            return Sale.all_tenants.none()
        qs = Sale.objects.prefetch_related("lines", "tenders")
        targets = scope_targets(get_actor(self.request), "sales.sale.view")
        if targets is not None:
            branches, registers = targets
            qs = qs.filter(Q(branch_id__in=branches) | Q(register_id__in=registers))
        params = self.request.query_params
        for param, field in (
            ("branch", "branch_id"),
            ("register", "register_id"),
            ("device", "device_id"),
        ):
            if params.get(param):
                qs = qs.filter(**{field: params[param]})
        return qs

    @extend_schema(
        parameters=[
            OpenApiParameter("branch", str),
            OpenApiParameter("register", str),
            OpenApiParameter("device", str),
        ]
    )
    def list(self, request, *args, **kwargs):
        return super().list(request, *args, **kwargs)
