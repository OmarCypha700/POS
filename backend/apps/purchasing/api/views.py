from django.db.models import Q
from drf_spectacular.utils import OpenApiParameter, extend_schema
from rest_framework import mixins, serializers, status, viewsets
from rest_framework.decorators import action
from rest_framework.response import Response

from apps.catalogue.models import Variant
from apps.organisations.models import Branch
from apps.platform_core.fields import ScopedPrimaryKeyRelatedField
from apps.platform_core.policy import get_actor, scope_branch_ids

from .. import services
from ..models import (
    GoodsReceipt,
    GoodsReceiptLine,
    PurchaseOrder,
    PurchaseOrderLine,
    Supplier,
    SupplierLedgerEntry,
)

QTY = {"max_digits": 14, "decimal_places": 3}
MONEY = {"max_digits": 18, "decimal_places": 4}
VIEW = "purchasing.supplier.view"


# ---------------------------------------------------------------- suppliers


class SupplierSerializer(serializers.ModelSerializer):
    class Meta:
        model = Supplier
        fields = [
            "id",
            "name",
            "phone",
            "email",
            "address",
            "note",
            "is_active",
            "balance",
            "created_at",
            "updated_at",
        ]
        read_only_fields = ["id", "balance", "created_at", "updated_at"]


class CreateSupplierSerializer(serializers.Serializer):
    name = serializers.CharField(max_length=120)
    phone = serializers.CharField(max_length=30, required=False, allow_blank=True)
    email = serializers.EmailField(required=False, allow_blank=True)
    address = serializers.CharField(max_length=200, required=False, allow_blank=True)
    note = serializers.CharField(max_length=300, required=False, allow_blank=True)
    opening_balance = serializers.DecimalField(
        required=False,
        allow_null=True,
        help_text="Already owed to the supplier when added (negative: they owe you)",
        **MONEY,
    )
    opening_balance_on = serializers.DateField(required=False, allow_null=True)


class UpdateSupplierSerializer(serializers.Serializer):
    name = serializers.CharField(max_length=120, required=False)
    phone = serializers.CharField(max_length=30, required=False, allow_blank=True)
    email = serializers.EmailField(required=False, allow_blank=True)
    address = serializers.CharField(max_length=200, required=False, allow_blank=True)
    note = serializers.CharField(max_length=300, required=False, allow_blank=True)
    is_active = serializers.BooleanField(required=False)


class SupplierLedgerEntrySerializer(serializers.ModelSerializer):
    recorded_by = serializers.CharField(source="membership.user.display_name", read_only=True)
    goods_receipt_id = serializers.SerializerMethodField()

    class Meta:
        model = SupplierLedgerEntry
        fields = [
            "id",
            "seq",
            "kind",
            "amount",
            "balance_after",
            "currency",
            "method",
            "reference",
            "note",
            "occurred_on",
            "recorded_at",
            "recorded_by",
            "goods_receipt_id",
        ]
        read_only_fields = fields

    def get_goods_receipt_id(self, obj) -> str | None:
        receipt = getattr(obj, "goods_receipt", None)
        return str(receipt.id) if receipt else None


class PaymentSerializer(serializers.Serializer):
    amount = serializers.DecimalField(**MONEY)
    method = serializers.ChoiceField(choices=SupplierLedgerEntry.Method.choices)
    reference = serializers.CharField(max_length=100, required=False, allow_blank=True)
    note = serializers.CharField(max_length=300, required=False, allow_blank=True)
    paid_on = serializers.DateField(required=False, allow_null=True)


class SupplierViewSet(mixins.ListModelMixin, mixins.RetrieveModelMixin, viewsets.GenericViewSet):
    """Suppliers and what the business owes them (step 4.7). The balance is the sum of the
    supplier's ledger: goods received add to it, recorded payments take it off."""

    serializer_class = SupplierSerializer
    isolation_model = Supplier
    pagination_ordering = "name"
    required_permissions = {
        "list": VIEW,
        "retrieve": VIEW,
        "create": "purchasing.supplier.manage",
        "partial_update": "purchasing.supplier.manage",
        "ledger": VIEW,
        "payments": "purchasing.payment.record",
    }

    def get_queryset(self):
        if getattr(self, "swagger_fake_view", False):
            return Supplier.all_tenants.none()
        qs = Supplier.objects.all()
        params = self.request.query_params
        if params.get("search"):
            term = params["search"].strip()
            qs = qs.filter(Q(name__icontains=term) | Q(phone__icontains=term))
        if params.get("active") in ("true", "false"):
            qs = qs.filter(is_active=params["active"] == "true")
        if params.get("owing") == "true":
            qs = qs.filter(balance__gt=0)
        return qs

    @extend_schema(
        parameters=[
            OpenApiParameter("search", str),
            OpenApiParameter("active", str, enum=["true", "false"]),
            OpenApiParameter("owing", str, enum=["true"], description="Only suppliers owed"),
        ]
    )
    def list(self, request, *args, **kwargs):
        return super().list(request, *args, **kwargs)

    @extend_schema(request=CreateSupplierSerializer, responses={201: SupplierSerializer})
    def create(self, request):
        data = CreateSupplierSerializer(data=request.data)
        data.is_valid(raise_exception=True)
        supplier = services.create_supplier(actor=get_actor(request), **data.validated_data)
        supplier.refresh_from_db()
        return Response(SupplierSerializer(supplier).data, status=status.HTTP_201_CREATED)

    @extend_schema(request=UpdateSupplierSerializer, responses=SupplierSerializer)
    def partial_update(self, request, pk=None):
        self.get_object()
        data = UpdateSupplierSerializer(data=request.data)
        data.is_valid(raise_exception=True)
        supplier = services.update_supplier(pk, actor=get_actor(request), **data.validated_data)
        return Response(SupplierSerializer(supplier).data)

    @extend_schema(responses=SupplierLedgerEntrySerializer(many=True))
    @action(detail=True, methods=["get"])
    def ledger(self, request, pk=None):
        """The supplier's ledger, newest first (the latest 200 entries)."""
        supplier = self.get_object()
        entries = (
            SupplierLedgerEntry.objects.filter(supplier=supplier)
            .select_related("membership__user", "goods_receipt")
            .order_by("-seq")[:200]
        )
        return Response(SupplierLedgerEntrySerializer(entries, many=True).data)

    @extend_schema(request=PaymentSerializer, responses={201: SupplierLedgerEntrySerializer})
    @action(detail=True, methods=["post"])
    def payments(self, request, pk=None):
        """Record a payment made to the supplier outside the app."""
        self.get_object()
        data = PaymentSerializer(data=request.data)
        data.is_valid(raise_exception=True)
        entry = services.record_payment(
            actor=get_actor(request), supplier_id=pk, **data.validated_data
        )
        return Response(SupplierLedgerEntrySerializer(entry).data, status=status.HTTP_201_CREATED)


# ---------------------------------------------------------------- purchase orders


class OrderLineSerializer(serializers.ModelSerializer):
    product_name = serializers.CharField(source="variant.product.name", read_only=True)
    variant_name = serializers.CharField(source="variant.name", read_only=True)
    sku = serializers.CharField(source="variant.sku", default=None, read_only=True)
    quantity_outstanding = serializers.SerializerMethodField()
    track_batches = serializers.BooleanField(source="variant.product.track_batches", read_only=True)

    class Meta:
        model = PurchaseOrderLine
        fields = [
            "id",
            "variant",
            "product_name",
            "variant_name",
            "sku",
            "quantity_ordered",
            "quantity_received",
            "quantity_outstanding",
            "unit_cost",
            "track_batches",
        ]
        read_only_fields = fields

    def get_quantity_outstanding(self, obj) -> str:
        return str(max(obj.quantity_ordered - obj.quantity_received, 0))


class OrderSerializer(serializers.ModelSerializer):
    supplier_name = serializers.CharField(source="supplier.name", read_only=True)
    branch_name = serializers.CharField(source="branch.name", read_only=True)
    created_by_name = serializers.CharField(source="created_by.user.display_name", read_only=True)
    lines = OrderLineSerializer(many=True, read_only=True)
    estimated_total = serializers.SerializerMethodField(
        help_text="Sum of quantity x agreed cost for lines with a cost"
    )

    class Meta:
        model = PurchaseOrder
        fields = [
            "id",
            "number",
            "status",
            "supplier",
            "supplier_name",
            "branch",
            "branch_name",
            "note",
            "expected_on",
            "created_by",
            "created_by_name",
            "created_at",
            "ordered_at",
            "closed_at",
            "estimated_total",
            "lines",
        ]
        read_only_fields = fields

    def get_estimated_total(self, obj) -> str:
        total = sum(
            (line.quantity_ordered * line.unit_cost for line in obj.lines.all() if line.unit_cost),
            0,
        )
        return str(services._round(total) if total else "0")


class LineInSerializer(serializers.Serializer):
    variant = ScopedPrimaryKeyRelatedField(Variant)
    quantity = serializers.DecimalField(**QTY)
    unit_cost = serializers.DecimalField(required=False, allow_null=True, **MONEY)


class DeliveryLineSerializer(LineInSerializer):
    batch_number = serializers.CharField(
        max_length=60, required=False, allow_blank=True, help_text="Products that track batches"
    )
    expiry_date = serializers.DateField(required=False, allow_null=True)


class CreateOrderSerializer(serializers.Serializer):
    supplier = ScopedPrimaryKeyRelatedField(Supplier)
    branch = ScopedPrimaryKeyRelatedField(Branch)
    lines = LineInSerializer(many=True)
    note = serializers.CharField(max_length=300, required=False, allow_blank=True)
    expected_on = serializers.DateField(required=False, allow_null=True)


class UpdateOrderSerializer(serializers.Serializer):
    supplier = ScopedPrimaryKeyRelatedField(Supplier, required=False)
    lines = LineInSerializer(many=True, required=False)
    note = serializers.CharField(max_length=300, required=False, allow_blank=True)
    expected_on = serializers.DateField(required=False, allow_null=True)


class OrderReasonSerializer(serializers.Serializer):
    reason = serializers.CharField(max_length=200, required=False, allow_blank=True)


class _BranchScoped(mixins.ListModelMixin, mixins.RetrieveModelMixin, viewsets.GenericViewSet):
    def _scope(self, qs):
        branches = scope_branch_ids(get_actor(self.request), VIEW)
        if branches is not None:
            qs = qs.filter(branch_id__in=branches)
        params = self.request.query_params
        for param in ("supplier", "branch", "status"):
            if params.get(param):
                field = param if param == "status" else f"{param}_id"
                qs = qs.filter(**{field: params[param]})
        return qs


class PurchaseOrderViewSet(_BranchScoped):
    """Simple purchase orders (step 4.7, D10): draft, sent to the supplier, then partly or
    fully received by goods received against it. They move no stock and no money."""

    serializer_class = OrderSerializer
    isolation_model = PurchaseOrder
    pagination_ordering = "-created_at"
    required_permissions = {
        "list": VIEW,
        "retrieve": VIEW,
        "create": services.ORDER_MANAGE,
        "partial_update": services.ORDER_MANAGE,
        "place": services.ORDER_MANAGE,
        "cancel": services.ORDER_MANAGE,
        "close": services.ORDER_MANAGE,
    }

    def get_queryset(self):
        if getattr(self, "swagger_fake_view", False):
            return PurchaseOrder.all_tenants.none()
        qs = PurchaseOrder.objects.select_related(
            "supplier", "branch", "created_by__user"
        ).prefetch_related("lines__variant__product")
        return self._scope(qs)

    @extend_schema(
        parameters=[
            OpenApiParameter("status", str, enum=PurchaseOrder.Status.values),
            OpenApiParameter("supplier", str),
            OpenApiParameter("branch", str),
        ]
    )
    def list(self, request, *args, **kwargs):
        return super().list(request, *args, **kwargs)

    def _detail(self, pk, code=status.HTTP_200_OK):
        return Response(OrderSerializer(self.get_queryset().get(pk=pk)).data, status=code)

    @extend_schema(request=CreateOrderSerializer, responses={201: OrderSerializer})
    def create(self, request):
        data = CreateOrderSerializer(data=request.data)
        data.is_valid(raise_exception=True)
        order = services.create_order(actor=get_actor(request), **data.validated_data)
        return self._detail(order.pk, status.HTTP_201_CREATED)

    @extend_schema(request=UpdateOrderSerializer, responses=OrderSerializer)
    def partial_update(self, request, pk=None):
        self.get_object()
        data = UpdateOrderSerializer(data=request.data)
        data.is_valid(raise_exception=True)
        services.update_order(pk, actor=get_actor(request), **data.validated_data)
        return self._detail(pk)

    @extend_schema(request=None, responses=OrderSerializer)
    @action(detail=True, methods=["post"])
    def place(self, request, pk=None):
        """The order was sent to the supplier."""
        self.get_object()
        services.place_order(pk, actor=get_actor(request))
        return self._detail(pk)

    @extend_schema(request=OrderReasonSerializer, responses=OrderSerializer)
    @action(detail=True, methods=["post"])
    def cancel(self, request, pk=None):
        self.get_object()
        data = OrderReasonSerializer(data=request.data)
        data.is_valid(raise_exception=True)
        services.cancel_order(pk, actor=get_actor(request), **data.validated_data)
        return self._detail(pk)

    @extend_schema(request=OrderReasonSerializer, responses=OrderSerializer)
    @action(detail=True, methods=["post"])
    def close(self, request, pk=None):
        """Partly received; the rest is no longer expected."""
        self.get_object()
        data = OrderReasonSerializer(data=request.data)
        data.is_valid(raise_exception=True)
        services.close_order(pk, actor=get_actor(request), **data.validated_data)
        return self._detail(pk)


# ---------------------------------------------------------------- goods received


class ReceiptLineSerializer(serializers.ModelSerializer):
    product_name = serializers.CharField(source="variant.product.name", read_only=True)
    variant_name = serializers.CharField(source="variant.name", read_only=True)
    sku = serializers.CharField(source="variant.sku", default=None, read_only=True)
    batch_number = serializers.SerializerMethodField()
    expiry_date = serializers.SerializerMethodField()

    def get_batch_number(self, line) -> str | None:
        batch = line.stock_movement.batch
        return batch.number if batch else None

    def get_expiry_date(self, line) -> str | None:
        batch = line.stock_movement.batch
        return batch.expiry_date.isoformat() if batch else None

    class Meta:
        model = GoodsReceiptLine
        fields = [
            "id",
            "variant",
            "product_name",
            "variant_name",
            "sku",
            "quantity",
            "unit_cost",
            "order_line",
            "stock_movement",
            "batch_number",
            "expiry_date",
        ]
        read_only_fields = fields


class ReceiptSerializer(serializers.ModelSerializer):
    supplier_name = serializers.CharField(source="supplier.name", read_only=True)
    branch_name = serializers.CharField(source="branch.name", read_only=True)
    purchase_order_number = serializers.CharField(
        source="purchase_order.number", default=None, read_only=True
    )
    received_by_name = serializers.CharField(source="received_by.user.display_name", read_only=True)
    lines = ReceiptLineSerializer(many=True, read_only=True)

    class Meta:
        model = GoodsReceipt
        fields = [
            "id",
            "number",
            "supplier",
            "supplier_name",
            "branch",
            "branch_name",
            "purchase_order",
            "purchase_order_number",
            "supplier_invoice_no",
            "note",
            "total",
            "currency",
            "received_by",
            "received_by_name",
            "received_at",
            "ledger_entry",
            "lines",
        ]
        read_only_fields = fields


class ReceiveSerializer(serializers.Serializer):
    supplier = ScopedPrimaryKeyRelatedField(Supplier, required=False, allow_null=True)
    branch = ScopedPrimaryKeyRelatedField(Branch, required=False, allow_null=True)
    purchase_order = ScopedPrimaryKeyRelatedField(
        PurchaseOrder,
        required=False,
        allow_null=True,
        help_text="Received against this order: its supplier and branch are used",
    )
    lines = DeliveryLineSerializer(many=True)
    supplier_invoice_no = serializers.CharField(max_length=60, required=False, allow_blank=True)
    invoice_date = serializers.DateField(required=False, allow_null=True)
    note = serializers.CharField(max_length=300, required=False, allow_blank=True)


class GoodsReceiptViewSet(_BranchScoped):
    """Goods received from suppliers (step 4.7). Recording one adds the stock (receipt
    movements) and what is owed to the supplier, together and linked both ways. Records
    are never edited: a mistake is corrected with a stock adjustment."""

    serializer_class = ReceiptSerializer
    isolation_model = GoodsReceipt
    pagination_ordering = "-received_at"
    required_permissions = {
        "list": VIEW,
        "retrieve": VIEW,
        "create": services.GOODS_RECEIVE,
    }

    def get_queryset(self):
        if getattr(self, "swagger_fake_view", False):
            return GoodsReceipt.all_tenants.none()
        qs = GoodsReceipt.objects.select_related(
            "supplier", "branch", "purchase_order", "received_by__user"
        ).prefetch_related("lines__variant__product", "lines__stock_movement__batch")
        params = self.request.query_params
        if params.get("purchase_order"):
            qs = qs.filter(purchase_order_id=params["purchase_order"])
        return self._scope(qs)

    @extend_schema(
        parameters=[
            OpenApiParameter("supplier", str),
            OpenApiParameter("branch", str),
            OpenApiParameter("purchase_order", str),
        ]
    )
    def list(self, request, *args, **kwargs):
        return super().list(request, *args, **kwargs)

    @extend_schema(request=ReceiveSerializer, responses={201: ReceiptSerializer})
    def create(self, request):
        data = ReceiveSerializer(data=request.data)
        data.is_valid(raise_exception=True)
        receipt = services.receive_goods(actor=get_actor(request), **data.validated_data)
        return Response(
            ReceiptSerializer(self.get_queryset().get(pk=receipt.pk)).data,
            status=status.HTTP_201_CREATED,
        )
