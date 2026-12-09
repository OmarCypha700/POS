from django.db.models import Q
from drf_spectacular.utils import OpenApiParameter, extend_schema, inline_serializer
from rest_framework import mixins, serializers, viewsets
from rest_framework.decorators import action
from rest_framework.response import Response

from apps.payments import services as payments
from apps.platform_core.policy import get_actor, scope_targets

from ..models import Sale, SaleLine, SaleRefund, SaleReversal, SaleReversalLine, SaleTender


class SaleLineSerializer(serializers.ModelSerializer):
    # Step 4.4: how many of this line came back in voids and returns so far.
    returned_quantity = serializers.SerializerMethodField()

    def get_returned_quantity(self, obj) -> str:
        total = sum((r.quantity for r in obj.reversal_lines.all()), 0)
        return f"{total:.3f}"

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
            "discount",
            "sale_discount_share",
            "net_total",
            "returned_quantity",
        ]
        read_only_fields = fields


class SaleTenderSerializer(serializers.ModelSerializer):
    class Meta:
        model = SaleTender
        fields = [
            "id",
            "method",
            "amount",
            "change",
            "reference",
            "verification",
            "payment_attempt_id",
        ]
        read_only_fields = fields


class SaleReversalLineSerializer(serializers.ModelSerializer):
    class Meta:
        model = SaleReversalLine
        fields = ["id", "sale_line", "quantity", "amount", "restock"]
        read_only_fields = fields


class SaleRefundSerializer(serializers.ModelSerializer):
    class Meta:
        model = SaleRefund
        fields = ["id", "method", "amount", "reference", "verification", "payment_attempt_id"]
        read_only_fields = fields


class SaleReversalSerializer(serializers.ModelSerializer):
    lines = SaleReversalLineSerializer(many=True, read_only=True)
    refunds = SaleRefundSerializer(many=True, read_only=True)

    class Meta:
        model = SaleReversal
        fields = [
            "id",
            "kind",
            "receipt_no",
            "register",
            "membership",
            "refund_total",
            "reason",
            "approval_ids",
            "device_created_at",
            "server_received_at",
            "lines",
            "refunds",
        ]
        read_only_fields = fields


class SaleSerializer(serializers.ModelSerializer):
    lines = SaleLineSerializer(many=True, read_only=True)
    tenders = SaleTenderSerializer(many=True, read_only=True)
    # Step 4.4: voids and returns of this sale. The sale itself never changes.
    reversals = SaleReversalSerializer(many=True, read_only=True)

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
            "discount_total",
            "sale_discount",
            "total",
            "tendered_total",
            "change_total",
            "device_created_at",
            "server_received_at",
            "customer_id",
            "lines",
            "tenders",
            "reversals",
        ]
        read_only_fields = fields


class AttachPaymentSerializer(serializers.Serializer):
    payment = serializers.UUIDField(help_text="The provider payment that was not used")
    reason = serializers.CharField(max_length=200)


class SaleViewSet(mixins.ListModelMixin, mixins.RetrieveModelMixin, viewsets.GenericViewSet):
    """Sales as recorded on the server. Writes arrive only through sync push."""

    serializer_class = SaleSerializer
    isolation_model = Sale
    pagination_ordering = "-server_received_at"
    required_permissions = {
        "list": "sales.sale.view",
        "retrieve": "sales.sale.view",
        "attach_payment": payments.ATTACH,
    }

    def get_queryset(self):
        if getattr(self, "swagger_fake_view", False):
            return Sale.all_tenants.none()
        qs = Sale.objects.prefetch_related(
            "lines__reversal_lines", "tenders", "reversals__lines", "reversals__refunds"
        )
        code = self.required_permissions.get(self.action, "sales.sale.view")
        targets = scope_targets(get_actor(self.request), code)
        if targets is not None:
            branches, registers = targets
            qs = qs.filter(Q(branch_id__in=branches) | Q(register_id__in=registers))
        params = self.request.query_params
        for param, field in (
            ("branch", "branch_id"),
            ("register", "register_id"),
            ("device", "device_id"),
            ("receipt_no", "receipt_no"),  # step 4.4: find a receipt to void or return
        ):
            if params.get(param):
                qs = qs.filter(**{field: params[param]})
        return qs

    @extend_schema(
        parameters=[
            OpenApiParameter("branch", str),
            OpenApiParameter("register", str),
            OpenApiParameter("device", str),
            OpenApiParameter("receipt_no", str, description="Exact receipt number"),
        ]
    )
    def list(self, request, *args, **kwargs):
        return super().list(request, *args, **kwargs)

    @extend_schema(
        request=AttachPaymentSerializer,
        responses=inline_serializer(
            "PaymentAttached",
            {
                "payment": serializers.UUIDField(),
                "sale_id": serializers.UUIDField(),
                "receipt_no": serializers.CharField(),
            },
        ),
    )
    @action(detail=True, methods=["post"], url_path="attach-payment")
    def attach_payment(self, request, pk=None):
        """Step 6.5 (doc 21 §5.5): a payment the provider confirmed but no sale used is
        attached to the sale it paid for, with a reason. The sale's own records are not
        changed."""
        sale = self.get_object()
        data = AttachPaymentSerializer(data=request.data)
        data.is_valid(raise_exception=True)
        attempt = payments.attach_to_sale(
            data.validated_data["payment"],
            sale_id=sale.id,
            receipt_no=sale.receipt_no,
            actor=get_actor(request),
            reason=data.validated_data["reason"],
        )
        return Response(
            {"payment": str(attempt.id), "sale_id": str(sale.id), "receipt_no": sale.receipt_no}
        )
