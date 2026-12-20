import base64
from datetime import timedelta
from decimal import Decimal

from django.db.models import F, Q
from django.http import HttpResponse
from django.shortcuts import get_object_or_404
from django.utils import timezone
from drf_spectacular.types import OpenApiTypes
from drf_spectacular.utils import OpenApiParameter, extend_schema, extend_schema_field
from rest_framework import mixins, serializers, status, viewsets
from rest_framework.decorators import action
from rest_framework.exceptions import PermissionDenied
from rest_framework.response import Response
from rest_framework.views import APIView

from apps.catalogue.models import Variant
from apps.organisations.models import Branch
from apps.platform_core.errors import DomainError
from apps.platform_core.fields import ScopedPrimaryKeyRelatedField
from apps.platform_core.policy import check, get_actor, scope_branch_ids

from .. import importer, services
from ..models import (
    Batch,
    BatchLevel,
    StockLevel,
    StockMovement,
    Stocktake,
    StocktakeLine,
    StockTransfer,
    StockTransferLine,
)

QTY = {"max_digits": 14, "decimal_places": 3}


class StockLevelSerializer(serializers.ModelSerializer):
    product_id = serializers.UUIDField(source="variant.product_id", read_only=True)
    product_name = serializers.CharField(source="variant.product.name", read_only=True)
    variant_name = serializers.CharField(source="variant.name", read_only=True)

    class Meta:
        model = StockLevel
        fields = [
            "id",
            "variant",
            "product_id",
            "product_name",
            "variant_name",
            "branch",
            "on_hand",
            "server_version",
            "updated_at",
        ]
        read_only_fields = fields


class StockMovementSerializer(serializers.ModelSerializer):
    unit_cost = serializers.SerializerMethodField()
    batch_number = serializers.CharField(source="batch.number", default=None, read_only=True)
    expiry_date = serializers.DateField(source="batch.expiry_date", default=None, read_only=True)

    class Meta:
        model = StockMovement
        fields = [
            "batch",
            "batch_number",
            "expiry_date",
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

    def get_queryset(self):
        qs = super().get_queryset()
        if getattr(self, "swagger_fake_view", False):
            return qs
        qs = qs.select_related("batch")
        number = self.request.query_params.get("batch_number")
        if number:  # a recall: everything that ever happened to it
            qs = qs.filter(batch__number__iexact=number.strip())
        return qs

    @extend_schema(
        parameters=[
            OpenApiParameter("branch", str),
            OpenApiParameter("variant", str),
            OpenApiParameter("product", str),
            OpenApiParameter("batch_number", str),
        ]
    )
    def list(self, request, *args, **kwargs):
        return super().list(request, *args, **kwargs)

    def get_serializer_context(self):
        show = check(get_actor(self.request), "catalogue.cost.view")
        return {**super().get_serializer_context(), "show_cost": show}


class BatchLevelSerializer(serializers.ModelSerializer):
    batch_number = serializers.CharField(source="batch.number", read_only=True)
    expiry_date = serializers.DateField(source="batch.expiry_date", read_only=True)
    days_left = serializers.SerializerMethodField()
    variant = serializers.UUIDField(source="batch.variant_id", read_only=True)
    product_name = serializers.CharField(source="batch.variant.product.name", read_only=True)
    variant_name = serializers.CharField(source="batch.variant.name", read_only=True)
    cost_value = serializers.SerializerMethodField()

    class Meta:
        model = BatchLevel
        fields = [
            "id",
            "batch",
            "batch_number",
            "expiry_date",
            "days_left",
            "variant",
            "product_name",
            "variant_name",
            "branch",
            "on_hand",
            "cost_value",
        ]
        read_only_fields = fields

    def get_days_left(self, obj) -> int:
        """Below zero means expired; 0 means today is the last day."""
        return (obj.batch.expiry_date - timezone.localdate()).days

    def get_cost_value(self, obj) -> str | None:
        cost = obj.batch.variant.cost_price
        if not self.context.get("show_cost") or cost is None:
            return None
        return str((cost * obj.on_hand).quantize(Decimal("0.01")))


class BatchCountLineSerializer(serializers.Serializer):
    batch_number = serializers.CharField(max_length=60)
    expiry_date = serializers.DateField()
    quantity = serializers.DecimalField(**QTY)


class BatchCountSerializer(serializers.Serializer):
    variant = ScopedPrimaryKeyRelatedField(Variant)
    branch = ScopedPrimaryKeyRelatedField(Branch)
    batches = BatchCountLineSerializer(many=True, max_length=100)


class BatchCountResultSerializer(serializers.Serializer):
    unbatched = serializers.DecimalField(**QTY)


class UnbatchedSerializer(serializers.Serializer):
    variant = serializers.UUIDField()
    product_name = serializers.CharField()
    variant_name = serializers.CharField()
    branch = serializers.UUIDField()
    unbatched = serializers.DecimalField(**QTY)


class StockBatchViewSet(mixins.ListModelMixin, viewsets.GenericViewSet):
    """What each branch holds of each batch, soonest to expire first (doc 30)."""

    serializer_class = BatchLevelSerializer
    isolation_model = BatchLevel
    pagination_ordering = "expiry"
    required_permissions = {
        "list": "inventory.stock.view",
        "unbatched": "inventory.stock.view",
        "count": "inventory.stock.adjust",
    }

    def get_queryset(self):
        if getattr(self, "swagger_fake_view", False):
            return BatchLevel.all_tenants.none()
        services.require_batches()
        qs = (
            BatchLevel.objects.select_related("batch__variant__product")
            .exclude(on_hand=0)
            .annotate(expiry=F("batch__expiry_date"))
        )
        branches = scope_branch_ids(get_actor(self.request), "inventory.stock.view")
        if branches is not None:
            qs = qs.filter(branch_id__in=branches)
        params = self.request.query_params
        for param, field in (("branch", "branch_id"), ("variant", "batch__variant_id")):
            if params.get(param):
                qs = qs.filter(**{field: params[param]})
        if params.get("batch_number"):
            qs = qs.filter(batch__number__iexact=params["batch_number"].strip())
        within = params.get("within")
        if within and within.isdigit():
            last = timezone.localdate() + timedelta(days=min(int(within), 3650))
            qs = qs.filter(batch__expiry_date__lte=last)
        if params.get("expired") == "true":
            qs = qs.filter(batch__expiry_date__lt=timezone.localdate())
        return qs

    def get_serializer_context(self):
        show = check(get_actor(self.request), "catalogue.cost.view")
        return {**super().get_serializer_context(), "show_cost": show}

    @extend_schema(
        parameters=[
            OpenApiParameter("branch", str),
            OpenApiParameter("variant", str),
            OpenApiParameter("batch_number", str),
            OpenApiParameter("within", int, description="Expiring in this many days or expired"),
            OpenApiParameter("expired", bool),
        ]
    )
    def list(self, request, *args, **kwargs):
        return super().list(request, *args, **kwargs)

    @extend_schema(
        parameters=[OpenApiParameter("branch", str)],
        responses=UnbatchedSerializer(many=True),
    )
    @action(detail=False, pagination_class=None)
    def unbatched(self, request):
        """Batch-tracked stock not fully in batches, at one branch or all you can see."""
        services.require_batches()
        branches = Branch.objects.all().order_by("name")
        allowed = scope_branch_ids(get_actor(request), "inventory.stock.view")
        if allowed is not None:
            branches = branches.filter(pk__in=allowed)
        wanted = request.query_params.get("branch")
        if wanted:
            branches = branches.filter(pk=serializers.UUIDField().run_validation(wanted))
        rows = [
            {
                "variant": variant.id,
                "product_name": variant.product.name,
                "variant_name": variant.name,
                "branch": branch.id,
                "unbatched": left,
            }
            for branch in branches
            for variant, left in services.unbatched_at(branch)
        ]
        return Response(UnbatchedSerializer(rows, many=True).data)

    @extend_schema(request=BatchCountSerializer, responses={201: BatchCountResultSerializer})
    @action(detail=False, methods=["post"])
    def count(self, request):
        data = BatchCountSerializer(data=request.data)
        data.is_valid(raise_exception=True)
        values = data.validated_data
        variant, branch = values["variant"], values["branch"]
        services.assign_batches(
            actor=get_actor(request), variant=variant, branch=branch, entries=values["batches"]
        )
        left = services.unbatched(variant, branch)
        return Response(
            BatchCountResultSerializer({"unbatched": left}).data, status=status.HTTP_201_CREATED
        )


class StockAdjustmentSerializer(serializers.Serializer):
    variant = ScopedPrimaryKeyRelatedField(Variant)
    branch = ScopedPrimaryKeyRelatedField(Branch)
    quantity_change = serializers.DecimalField(required=False, allow_null=True, **QTY)
    counted_quantity = serializers.DecimalField(required=False, allow_null=True, **QTY)
    note = serializers.CharField(required=False, allow_blank=True, max_length=300)
    reason = serializers.ChoiceField(
        choices=list(services.ADJUST_REASONS),
        required=False,
        help_text="adjustment (either way), correction, damaged, expired, theft, found",
    )
    batch = ScopedPrimaryKeyRelatedField(
        Batch, required=False, allow_null=True, help_text="Left out: the stock in no batch"
    )


class StockAdjustmentResultSerializer(serializers.Serializer):
    movement = StockMovementSerializer(allow_null=True)  # null for a first count of zero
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
        # A count that does not say which batch may mean the whole product (an app from
        # before batches), and would be added on top of the batches.
        if (
            "batch" not in request.data
            and values.get("counted_quantity") is not None
            and services.holds_batches(values["variant"], values["branch"])
        ):
            raise DomainError(
                "This product is counted by batch. Update the app, then choose the batch.",
                code="batch_required",
            )
        movement, level = services.adjust_stock(actor=actor, **values)
        context = {"show_cost": check(actor, "catalogue.cost.view")}
        return Response(
            {
                "movement": StockMovementSerializer(movement, context=context).data
                if movement
                else None,
                "level": StockLevelSerializer(level).data,
            },
            status=status.HTTP_201_CREATED,
        )


# ---------------------------------------------------------------- transfers (step 4.6)


class TransferLineSerializer(serializers.ModelSerializer):
    product_name = serializers.CharField(source="variant.product.name", read_only=True)
    variant_name = serializers.CharField(source="variant.name", read_only=True)
    sku = serializers.CharField(source="variant.sku", default=None, read_only=True)
    shortfall = serializers.SerializerMethodField()
    batch_number = serializers.CharField(source="batch.number", default=None, read_only=True)
    expiry_date = serializers.DateField(source="batch.expiry_date", default=None, read_only=True)

    class Meta:
        model = StockTransferLine
        fields = [
            "id",
            "variant",
            "batch",
            "batch_number",
            "expiry_date",
            "product_name",
            "variant_name",
            "sku",
            "quantity_sent",
            "quantity_received",
            "shortfall",
        ]
        read_only_fields = fields

    def get_shortfall(self, obj) -> str | None:
        if obj.quantity_received is None:
            return None
        return str(obj.quantity_sent - obj.quantity_received)


class TransferSerializer(serializers.ModelSerializer):
    from_branch_name = serializers.CharField(source="from_branch.name", read_only=True)
    to_branch_name = serializers.CharField(source="to_branch.name", read_only=True)
    sent_by_name = serializers.CharField(source="sent_by.user.display_name", read_only=True)
    received_by_name = serializers.CharField(
        source="received_by.user.display_name", default=None, read_only=True
    )
    lines = TransferLineSerializer(many=True, read_only=True)

    class Meta:
        model = StockTransfer
        fields = [
            "id",
            "number",
            "status",
            "from_branch",
            "from_branch_name",
            "to_branch",
            "to_branch_name",
            "note",
            "sent_by",
            "sent_by_name",
            "sent_at",
            "received_by",
            "received_by_name",
            "received_at",
            "receive_note",
            "lines",
        ]
        read_only_fields = fields


class SendLineSerializer(serializers.Serializer):
    variant = ScopedPrimaryKeyRelatedField(Variant)
    quantity = serializers.DecimalField(**QTY)
    batch = ScopedPrimaryKeyRelatedField(Batch, required=False, allow_null=True)


class SendTransferSerializer(serializers.Serializer):
    from_branch = ScopedPrimaryKeyRelatedField(Branch)
    to_branch = ScopedPrimaryKeyRelatedField(Branch)
    lines = SendLineSerializer(many=True)
    note = serializers.CharField(required=False, allow_blank=True, max_length=300)


class ReceiveLineSerializer(serializers.Serializer):
    line = serializers.UUIDField()
    quantity_received = serializers.DecimalField(**QTY)


class ReceiveTransferSerializer(serializers.Serializer):
    lines = ReceiveLineSerializer(
        many=True, required=False, help_text="Lines left out arrived in full"
    )
    note = serializers.CharField(required=False, allow_blank=True, max_length=300)


class ReasonSerializer(serializers.Serializer):
    reason = serializers.CharField(required=False, allow_blank=True, max_length=300)


class StockTransferViewSet(
    mixins.ListModelMixin, mixins.RetrieveModelMixin, viewsets.GenericViewSet
):
    """Stock sent between branches (step 4.6). Sending takes the stock out of the sending
    branch at once; it is "in transit" until the other branch receives it. Online only."""

    serializer_class = TransferSerializer
    isolation_model = StockTransfer
    pagination_ordering = "-sent_at"
    required_permissions = {
        "list": "inventory.stock.view",
        "retrieve": "inventory.stock.view",
        "create": "inventory.transfer.send",
        "receive": "inventory.transfer.receive",
        "cancel": "inventory.transfer.send",
    }

    def get_queryset(self):
        if getattr(self, "swagger_fake_view", False):
            return StockTransfer.all_tenants.none()
        qs = StockTransfer.objects.select_related(
            "from_branch", "to_branch", "sent_by__user", "received_by__user"
        ).prefetch_related("lines__variant__product", "lines__batch")
        branches = scope_branch_ids(get_actor(self.request), "inventory.stock.view")
        if branches is not None:
            qs = qs.filter(Q(from_branch_id__in=branches) | Q(to_branch_id__in=branches))
        params = self.request.query_params
        if params.get("status"):
            qs = qs.filter(status=params["status"])
        if params.get("branch"):
            qs = qs.filter(Q(from_branch_id=params["branch"]) | Q(to_branch_id=params["branch"]))
        return qs

    def get_object(self):
        # A transfer concerns two branches, so the usual one-branch object check does not
        # fit: the list is already limited to transfers from or to the actor's branches, and
        # the services check sending at the sending branch and receiving at the other.
        return get_object_or_404(self.get_queryset(), pk=self.kwargs["pk"])

    @extend_schema(
        parameters=[
            OpenApiParameter("status", str, enum=StockTransfer.Status.values),
            OpenApiParameter("branch", str, description="Sent from or to this branch"),
        ]
    )
    def list(self, request, *args, **kwargs):
        return super().list(request, *args, **kwargs)

    @extend_schema(request=SendTransferSerializer, responses={201: TransferSerializer})
    def create(self, request):
        data = SendTransferSerializer(data=request.data)
        data.is_valid(raise_exception=True)
        transfer = services.send_transfer(actor=get_actor(request), **data.validated_data)
        return Response(
            TransferSerializer(self.get_queryset().get(pk=transfer.pk)).data,
            status=status.HTTP_201_CREATED,
        )

    @extend_schema(request=ReceiveTransferSerializer, responses=TransferSerializer)
    @action(detail=True, methods=["post"])
    def receive(self, request, pk=None):
        self.get_object()
        data = ReceiveTransferSerializer(data=request.data)
        data.is_valid(raise_exception=True)
        values = data.validated_data
        services.receive_transfer(
            actor=get_actor(request),
            transfer_id=pk,
            received={row["line"]: row["quantity_received"] for row in values.get("lines", [])},
            note=values.get("note", ""),
        )
        return Response(TransferSerializer(self.get_queryset().get(pk=pk)).data)

    @extend_schema(request=ReasonSerializer, responses=TransferSerializer)
    @action(detail=True, methods=["post"])
    def cancel(self, request, pk=None):
        self.get_object()
        data = ReasonSerializer(data=request.data)
        data.is_valid(raise_exception=True)
        services.cancel_transfer(
            actor=get_actor(request), transfer_id=pk, reason=data.validated_data.get("reason", "")
        )
        return Response(TransferSerializer(self.get_queryset().get(pk=pk)).data)


# ---------------------------------------------------------------- stocktakes (step 4.6)


class StocktakeLineSerializer(serializers.ModelSerializer):
    product_name = serializers.CharField(source="variant.product.name", read_only=True)
    variant_name = serializers.CharField(source="variant.name", read_only=True)
    sku = serializers.CharField(source="variant.sku", default=None, read_only=True)
    counted_by_name = serializers.CharField(
        source="counted_by.user.display_name", default=None, read_only=True
    )
    difference = serializers.DecimalField(read_only=True, **QTY)
    unit_cost = serializers.SerializerMethodField()
    batch_number = serializers.CharField(source="batch.number", default=None, read_only=True)
    expiry_date = serializers.DateField(source="batch.expiry_date", default=None, read_only=True)
    track_batches = serializers.BooleanField(source="variant.product.track_batches", read_only=True)

    class Meta:
        model = StocktakeLine
        fields = [
            "id",
            "variant",
            "batch",
            "batch_number",
            "expiry_date",
            "track_batches",
            "product_name",
            "variant_name",
            "sku",
            "counted",
            "expected",
            "difference",
            "counted_at",
            "counted_by_name",
            "unit_cost",
        ]
        read_only_fields = fields

    def get_unit_cost(self, obj) -> str | None:
        if not self.context.get("show_cost") or obj.unit_cost is None:
            return None
        return str(obj.unit_cost)


class StocktakeSerializer(serializers.ModelSerializer):
    branch_name = serializers.CharField(source="branch.name", read_only=True)
    started_by_name = serializers.CharField(source="started_by.user.display_name", read_only=True)
    submitted_by_name = serializers.CharField(
        source="submitted_by.user.display_name", default=None, read_only=True
    )
    totals = serializers.SerializerMethodField(
        help_text="Live while counting: lines_counted, lines_different, difference_value "
        "(at cost; null without cost permission), percent_different, lines_total"
    )
    approval_status = serializers.SerializerMethodField(
        help_text="Of the approval request, while waiting: pending, approved, declined, "
        "cancelled or expired"
    )

    class Meta:
        model = Stocktake
        fields = [
            "id",
            "number",
            "status",
            "branch",
            "branch_name",
            "note",
            "started_by",
            "started_by_name",
            "created_at",
            "submitted_by",
            "submitted_by_name",
            "submitted_at",
            "applied_at",
            "approval_request_id",
            "approval_status",
            "totals",
        ]
        read_only_fields = fields

    def get_totals(self, obj) -> dict:
        totals = services.stocktake_totals(obj)
        return {
            "lines_total": len({line.variant_id for line in obj.lines.all()}),
            "lines_counted": totals["lines_counted"],
            "lines_different": totals["lines_different"],
            "percent_different": (
                None if totals["percent_different"] is None else str(totals["percent_different"])
            ),
            "difference_value": (
                str(totals["difference_value"]) if self.context.get("show_cost") else None
            ),
        }

    def get_approval_status(self, obj) -> str | None:
        if obj.status != Stocktake.Status.WAITING_APPROVAL:
            return None
        return services.approvals.request_status(obj.approval_request_id)


class StocktakeDetailSerializer(StocktakeSerializer):
    lines = serializers.SerializerMethodField()

    class Meta(StocktakeSerializer.Meta):
        fields = [*StocktakeSerializer.Meta.fields, "lines"]
        read_only_fields = fields

    @extend_schema_field(StocktakeLineSerializer(many=True))
    def get_lines(self, obj):
        lines = obj.lines.select_related(
            "variant__product", "counted_by__user", "batch"
        ).order_by(
            "variant__product__name",
            "variant__name",
            "variant_id",
            F("batch__expiry_date").asc(nulls_last=True),  # the stock in no batch last
        )
        return StocktakeLineSerializer(lines, many=True, context=self.context).data


class StartStocktakeSerializer(serializers.Serializer):
    branch = ScopedPrimaryKeyRelatedField(Branch)
    note = serializers.CharField(required=False, allow_blank=True, max_length=300)
    variants = ScopedPrimaryKeyRelatedField(
        Variant, many=True, required=False, help_text="Leave out to count every product"
    )


class CountSerializer(serializers.Serializer):
    variant = serializers.UUIDField()
    counted = serializers.DecimalField(allow_null=True, help_text="null clears the count", **QTY)
    batch = serializers.UUIDField(required=False, allow_null=True)
    batch_number = serializers.CharField(required=False, max_length=60, help_text="A batch found")
    expiry_date = serializers.DateField(required=False)


class StocktakeViewSet(mixins.ListModelMixin, mixins.RetrieveModelMixin, viewsets.GenericViewSet):
    """Stocktakes (step 4.6): a count sheet per branch. Differences are applied to the
    ledger when submitted, or once approved if they are large (D12). Online only."""

    serializer_class = StocktakeSerializer
    isolation_model = Stocktake
    pagination_ordering = "-created_at"
    required_permissions = {
        "list": "inventory.stock.view",
        "retrieve": "inventory.stock.view",
        "create": "inventory.stock.adjust",
        "count": "inventory.stock.adjust",
        "submit": "inventory.stock.adjust",
        "reopen": "inventory.stock.adjust",
        "apply": "inventory.stock.adjust",
        "cancel": "inventory.stock.adjust",
        "approve": "inventory.stocktake.approve",
        "decline": "inventory.stocktake.approve",
    }

    def get_queryset(self):
        if getattr(self, "swagger_fake_view", False):
            return Stocktake.all_tenants.none()
        qs = Stocktake.objects.select_related(
            "branch", "started_by__user", "submitted_by__user"
        ).prefetch_related("lines")
        branches = scope_branch_ids(get_actor(self.request), "inventory.stock.view")
        if branches is not None:
            qs = qs.filter(branch_id__in=branches)
        params = self.request.query_params
        if params.get("status"):
            qs = qs.filter(status=params["status"])
        if params.get("branch"):
            qs = qs.filter(branch_id=params["branch"])
        return qs

    def get_serializer_class(self):
        return StocktakeSerializer if self.action == "list" else StocktakeDetailSerializer

    def get_serializer_context(self):
        show = check(get_actor(self.request), "catalogue.cost.view")
        return {**super().get_serializer_context(), "show_cost": show}

    def _detail(self, pk, code=status.HTTP_200_OK):
        stocktake = self.get_queryset().get(pk=pk)
        return Response(
            StocktakeDetailSerializer(stocktake, context=self.get_serializer_context()).data,
            status=code,
        )

    @extend_schema(
        parameters=[
            OpenApiParameter("status", str, enum=Stocktake.Status.values),
            OpenApiParameter("branch", str),
        ]
    )
    def list(self, request, *args, **kwargs):
        return super().list(request, *args, **kwargs)

    @extend_schema(request=StartStocktakeSerializer, responses={201: StocktakeDetailSerializer})
    def create(self, request):
        data = StartStocktakeSerializer(data=request.data)
        data.is_valid(raise_exception=True)
        values = data.validated_data
        stocktake = services.start_stocktake(
            actor=get_actor(request),
            branch=values["branch"],
            note=values.get("note", ""),
            variants=values.get("variants") or None,
        )
        return self._detail(stocktake.pk, status.HTTP_201_CREATED)

    @extend_schema(request=CountSerializer, responses=StocktakeLineSerializer)
    @action(detail=True, methods=["post"])
    def count(self, request, pk=None):
        self.get_object()
        data = CountSerializer(data=request.data)
        data.is_valid(raise_exception=True)
        line = services.count_line(
            actor=get_actor(request),
            stocktake_id=pk,
            variant_id=data.validated_data["variant"],
            counted=data.validated_data["counted"],
            batch_id=data.validated_data.get("batch"),
            batch_number=data.validated_data.get("batch_number"),
            expiry_date=data.validated_data.get("expiry_date"),
        )
        return Response(StocktakeLineSerializer(line, context=self.get_serializer_context()).data)

    def _act(self, request, pk, func, **kwargs):
        self.get_object()
        func(stocktake_id=pk, **kwargs)
        return self._detail(pk)

    @extend_schema(request=None, responses=StocktakeDetailSerializer)
    @action(detail=True, methods=["post"])
    def submit(self, request, pk=None):
        """Finish counting: applied at once, or waits for approval if the differences are
        large (D12)."""
        return self._act(
            request,
            pk,
            services.submit_stocktake,
            actor=get_actor(request),
            device=request.auth.device,
        )

    @extend_schema(request=ReasonSerializer, responses=StocktakeDetailSerializer)
    @action(detail=True, methods=["post"])
    def approve(self, request, pk=None):
        data = ReasonSerializer(data=request.data)
        data.is_valid(raise_exception=True)
        return self._act(
            request,
            pk,
            services.approve_stocktake,
            approver=get_actor(request),
            device=request.auth.device,
            reason=data.validated_data.get("reason", ""),
        )

    @extend_schema(request=ReasonSerializer, responses=StocktakeDetailSerializer)
    @action(detail=True, methods=["post"])
    def decline(self, request, pk=None):
        data = ReasonSerializer(data=request.data)
        data.is_valid(raise_exception=True)
        return self._act(
            request,
            pk,
            services.decline_stocktake,
            approver=get_actor(request),
            device=request.auth.device,
            reason=data.validated_data.get("reason", ""),
        )

    @extend_schema(request=None, responses=StocktakeDetailSerializer)
    @action(detail=True, methods=["post"])
    def reopen(self, request, pk=None):
        return self._act(request, pk, services.reopen_stocktake, actor=get_actor(request))

    @extend_schema(request=None, responses=StocktakeDetailSerializer)
    @action(detail=True, methods=["post"])
    def apply(self, request, pk=None):
        """Apply a stocktake a manager approved on the approvals screen."""
        return self._act(request, pk, services.apply_stocktake, actor=get_actor(request))

    @extend_schema(request=ReasonSerializer, responses=StocktakeDetailSerializer)
    @action(detail=True, methods=["post"])
    def cancel(self, request, pk=None):
        data = ReasonSerializer(data=request.data)
        data.is_valid(raise_exception=True)
        return self._act(
            request,
            pk,
            services.cancel_stocktake,
            actor=get_actor(request),
            reason=data.validated_data.get("reason", ""),
        )


# ---------------------------------------------------------------- item import and export


class ItemImportSerializer(serializers.Serializer):
    csv = serializers.CharField(required=False, trim_whitespace=False)
    xlsx = serializers.CharField(required=False, help_text="An Excel file, base64 encoded")
    branch = ScopedPrimaryKeyRelatedField(Branch, required=False, allow_null=True)
    dry_run = serializers.BooleanField(default=True)
    existing_items = serializers.ChoiceField(
        ["add", "update"],
        default="add",
        help_text="add: only new items. update: also change items found by SKU or barcode",
    )

    def validate(self, attrs):
        if ("csv" in attrs) == ("xlsx" in attrs):
            raise serializers.ValidationError("Send either csv or xlsx.")
        return attrs


def _file_response(table, fmt, name):
    if fmt == "xlsx":
        response = HttpResponse(importer.to_xlsx(table), content_type=importer.XLSX_TYPE)
    else:
        response = HttpResponse(importer.to_csv(table), content_type=importer.CSV_TYPE)
        fmt = "csv"
    response["Content-Disposition"] = f'attachment; filename="{name}.{fmt}"'
    return response


class ItemImportView(APIView):
    """Bulk add items from a CSV or Excel file. With dry_run true (the default) it only checks
    the file and reports; with dry_run false it creates every item, or none if any row is wrong."""

    required_permissions = {
        "GET": "catalogue.product.create",
        "POST": "catalogue.product.create",
    }

    @extend_schema(request=ItemImportSerializer, responses={200: dict, 201: dict})
    def post(self, request):
        data = ItemImportSerializer(data=request.data)
        data.is_valid(raise_exception=True)
        values = data.validated_data
        if "xlsx" in values:
            try:
                raw = base64.b64decode(values["xlsx"], validate=True)
            except ValueError:
                raise serializers.ValidationError({"xlsx": "Not a valid file upload."}) from None
            table = importer.table_from_xlsx(raw)
        else:
            table = importer.table_from_csv(values["csv"])
        actor = get_actor(request)
        branch = values.get("branch")
        can_see_cost = check(actor, "catalogue.cost.view")
        mode = values["existing_items"]
        report = importer.check_rows(table, can_see_cost=can_see_cost, branch=branch, mode=mode)
        if report["updated"] and not check(actor, "catalogue.product.edit"):
            raise PermissionDenied("You cannot change existing products.")
        if branch is not None and report["with_opening_stock"]:
            if not check(actor, "inventory.stock.adjust", branch_id=branch.id):
                raise PermissionDenied("You cannot set opening stock at this branch.")
        if values["dry_run"]:
            return Response(importer.plain_report(report))
        report = importer.import_rows(
            table, actor=actor, can_see_cost=can_see_cost, branch=branch, mode=mode
        )
        return Response(importer.plain_report(report), status=status.HTTP_201_CREATED)

    @extend_schema(
        parameters=[OpenApiParameter("file", str, enum=["csv", "xlsx"])],
        responses={200: OpenApiTypes.BINARY},
    )
    def get(self, request):
        """The template file: the columns and two example rows, as CSV or Excel."""
        return _file_response(
            importer.template_table(), request.query_params.get("file"), "items-template"
        )


class ItemExportView(APIView):
    """Every active product in the import columns, as CSV or Excel, so the file can be edited
    in a spreadsheet or used to set up another business."""

    required_permissions = {"GET": "catalogue.product.view"}

    @extend_schema(
        parameters=[
            OpenApiParameter("file", str, enum=["csv", "xlsx"]),
            OpenApiParameter("branch", str, description="Branch whose stock on hand is included"),
        ],
        responses={200: OpenApiTypes.BINARY},
    )
    def get(self, request):
        actor = get_actor(request)
        branch = None
        if request.query_params.get("branch"):
            branch = get_object_or_404(Branch, pk=request.query_params["branch"])
            if not check(actor, "inventory.stock.view", branch_id=branch.id):
                raise PermissionDenied("You cannot see stock at this branch.")
        table = importer.export_table(
            can_see_cost=check(actor, "catalogue.cost.view"), branch=branch
        )
        return _file_response(table, request.query_params.get("file"), "items")
