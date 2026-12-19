from django.conf import settings
from django.db import transaction
from django.utils.decorators import method_decorator
from drf_spectacular.utils import OpenApiParameter, extend_schema, inline_serializer
from rest_framework import mixins, serializers, viewsets
from rest_framework.decorators import action
from rest_framework.response import Response
from rest_framework.views import APIView

from apps.platform_core.policy import AUTHENTICATED, get_actor, scope_branch_ids

from .. import services
from ..models import ConflictRecord


class PushSerializer(serializers.Serializer):
    batch_id = serializers.UUIDField()
    client_schema_version = serializers.IntegerField(min_value=0)
    app_version = serializers.CharField(max_length=50, required=False, allow_blank=True)
    # Step 9.3: this till understands the answer "held" (a business being moved).
    accepts_held = serializers.BooleanField(required=False, default=False)
    events = serializers.ListField(
        child=serializers.JSONField(), allow_empty=True, max_length=settings.SYNC_MAX_BATCH
    )


class EventResultSerializer(serializers.Serializer):
    event_id = serializers.CharField(allow_null=True)
    idempotency_key = serializers.CharField(allow_null=True)
    status = serializers.ChoiceField(
        choices=["accepted", "accepted_with_conflict", "duplicate", "rejected", "held"]
    )
    original_status = serializers.CharField(required=False)
    sale_id = serializers.UUIDField(required=False)
    receipt_no = serializers.CharField(required=False)
    server_total = serializers.CharField(required=False)
    # Step 3.3: events that change a customer report the customer's version after the
    # change, so the device knows when its pulled balance already includes it.
    customer_id = serializers.UUIDField(required=False)
    customer_version = serializers.IntegerField(required=False)
    payment_id = serializers.UUIDField(required=False)
    expense_id = serializers.UUIDField(required=False)  # step 3.4
    # Step 4.1: till shifts. A closed shift reports the server's figures.
    shift_id = serializers.UUIDField(required=False)
    movement_id = serializers.UUIDField(required=False)
    expected_cash = serializers.CharField(required=False)
    counted_cash = serializers.CharField(required=False)
    difference = serializers.CharField(required=False)
    # Step 4.4: a void or return reports the server's refund total.
    reversal_id = serializers.UUIDField(required=False)
    refund_total = serializers.CharField(required=False)
    opening_id = serializers.UUIDField(required=False)  # step 7.5: a drawer opening
    conflicts = serializers.ListField(child=serializers.DictField(), required=False)
    error_code = serializers.CharField(required=False)
    error_detail = serializers.CharField(required=False)


class PushResponseSerializer(serializers.Serializer):
    batch_id = serializers.UUIDField()
    server_time = serializers.DateTimeField()
    results = EventResultSerializer(many=True)
    # Step 9.4: present once the business has moved: the address to open instead.
    moved_to = serializers.CharField(required=False)


@method_decorator(transaction.non_atomic_requests, name="dispatch")
class PushView(APIView):
    """Send a batch of events (oldest first). Each event gets its own result; a failure in one
    never undoes the others, so this view manages its own transactions.

    Any signed-in member's device may push: a sale already completed offline is never refused
    for permission reasons; it is recorded and flagged (`permission_changed`) instead.
    """

    required_permissions = {"POST": AUTHENTICATED}
    allowed_while_frozen = True  # held, not applied (step 9.3)

    @extend_schema(request=PushSerializer, responses=PushResponseSerializer)
    def post(self, request):
        data = PushSerializer(data=request.data)
        data.is_valid(raise_exception=True)
        result = services.push(
            device=request.auth.device, membership=get_actor(request), **data.validated_data
        )
        return Response(PushResponseSerializer(result).data)


_CHANGES = inline_serializer(
    "PullResponse",
    {
        "cursor": serializers.IntegerField(),
        "scope": serializers.CharField(),
        "has_more": serializers.BooleanField(),
        "server_time": serializers.DateTimeField(),
        "changes": inline_serializer(
            "PullChanges",
            {
                "customers": serializers.ListField(child=serializers.DictField()),
                "categories": serializers.ListField(child=serializers.DictField()),
                "expense_categories": serializers.ListField(child=serializers.DictField()),
                "products": serializers.ListField(child=serializers.DictField()),
                "variants": serializers.ListField(child=serializers.DictField()),
                "barcodes": serializers.ListField(child=serializers.DictField()),
                "stock_levels": serializers.ListField(child=serializers.DictField()),
            },
        ),
    },
)


class PullView(APIView):
    """Catalogue, prices, barcodes and stock changed since `cursor`. Repeat with the returned
    cursor while `has_more` is true."""

    required_permissions = {"GET": "catalogue.product.view"}

    @extend_schema(
        parameters=[
            OpenApiParameter(
                "cursor", int, description="Last cursor received; 0 or omitted = from the start"
            ),
            OpenApiParameter("limit", int, description=f"1-{settings.SYNC_MAX_PULL}"),
            OpenApiParameter(
                "scope",
                str,
                description="The `scope` last received; `resync_required` if it has changed",
            ),
        ],
        responses=_CHANGES,
    )
    def get(self, request):
        try:
            cursor = int(request.query_params.get("cursor", 0))
            limit = int(request.query_params.get("limit", 500))
        except ValueError as exc:
            raise serializers.ValidationError(
                {"cursor": "cursor and limit must be integers"}
            ) from exc
        if cursor < 0 or not 1 <= limit <= settings.SYNC_MAX_PULL:
            raise serializers.ValidationError(
                {"limit": f"cursor >= 0 and 1 <= limit <= {settings.SYNC_MAX_PULL}"}
            )
        return Response(
            services.pull(
                device=request.auth.device,
                membership=get_actor(request),
                cursor=cursor,
                limit=limit,
                scope=request.query_params.get("scope"),
            )
        )


class BootstrapView(APIView):
    """Everything this device needs, from scratch (new device, or after `resync_required`)."""

    required_permissions = {"GET": "catalogue.product.view"}

    @extend_schema(responses=_CHANGES)
    def get(self, request):
        return Response(
            services.bootstrap(device=request.auth.device, membership=get_actor(request))
        )


class StatusView(APIView):
    """The server's view of this device: highest sequence received, gaps, open conflicts."""

    required_permissions = {"GET": AUTHENTICATED}

    @extend_schema(
        responses=inline_serializer(
            "SyncStatus",
            {
                "device_id": serializers.UUIDField(),
                "highest_seq": serializers.IntegerField(),
                "missing_seqs": serializers.ListField(child=serializers.IntegerField()),
                "gap_overflow": serializers.BooleanField(),
                "last_push_at": serializers.DateTimeField(allow_null=True),
                "last_pull_at": serializers.DateTimeField(allow_null=True),
                "last_pull_cursor": serializers.IntegerField(),
                "server_cursor": serializers.IntegerField(),
                "min_client_schema": serializers.IntegerField(),
                "open_conflicts": serializers.IntegerField(),
            },
        )
    )
    def get(self, request):
        return Response(services.status(device=request.auth.device))


class ConflictSerializer(serializers.ModelSerializer):
    class Meta:
        model = ConflictRecord
        fields = [
            "id",
            "type",
            "severity",
            "status",
            "branch",
            "sale_id",
            "variant_id",
            "details",
            "resolution_note",
            "resolved_by_membership_id",
            "resolved_at",
            "created_at",
        ]
        read_only_fields = fields


class CloseConflictSerializer(serializers.Serializer):
    status = serializers.ChoiceField(
        choices=[ConflictRecord.Status.RESOLVED, ConflictRecord.Status.DISMISSED]
    )
    note = serializers.CharField(required=False, allow_blank=True, max_length=1000)


class ConflictViewSet(mixins.ListModelMixin, mixins.RetrieveModelMixin, viewsets.GenericViewSet):
    """Items needing a manager's attention, raised when a synced sale broke a rule."""

    serializer_class = ConflictSerializer
    isolation_model = ConflictRecord
    pagination_ordering = "-created_at"
    required_permissions = {
        "list": "sync.conflict.view",
        "retrieve": "sync.conflict.view",
        "close": "sync.conflict.resolve",
    }

    def get_queryset(self):
        if getattr(self, "swagger_fake_view", False):
            return ConflictRecord.all_tenants.none()
        qs = ConflictRecord.objects.all()
        branches = scope_branch_ids(get_actor(self.request), "sync.conflict.view")
        if branches is not None:
            qs = qs.filter(branch_id__in=branches)
        params = self.request.query_params
        for param in ("status", "type", "severity"):
            if params.get(param):
                qs = qs.filter(**{param: params[param]})
        return qs

    @extend_schema(
        parameters=[
            OpenApiParameter("status", str, enum=["open", "resolved", "dismissed"]),
            OpenApiParameter("type", str),
            OpenApiParameter("severity", str, enum=["info", "warning", "high"]),
        ]
    )
    def list(self, request, *args, **kwargs):
        return super().list(request, *args, **kwargs)

    @extend_schema(request=CloseConflictSerializer, responses=ConflictSerializer)
    @action(detail=True, methods=["post"])
    def close(self, request, pk=None):
        conflict = self.get_object()
        data = CloseConflictSerializer(data=request.data)
        data.is_valid(raise_exception=True)
        services.close_conflict(conflict, actor=get_actor(request), **data.validated_data)
        return Response(ConflictSerializer(conflict).data)
