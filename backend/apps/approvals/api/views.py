from django.db import transaction
from django.db.models import Q
from django.utils import timezone
from django.utils.decorators import method_decorator
from drf_spectacular.utils import OpenApiParameter, extend_schema
from rest_framework import mixins, serializers, status, viewsets
from rest_framework.decorators import action
from rest_framework.response import Response
from rest_framework.views import APIView

from apps.access_control.models import Role
from apps.platform_core.policy import AUTHENTICATED, check, get_actor, scope_targets

from .. import services
from ..models import ApprovalDecision, ApprovalDelegation, ApprovalRequest


class DecisionSerializer(serializers.ModelSerializer):
    approver_name = serializers.CharField(
        source="approver.user.display_name", default=None, read_only=True
    )

    class Meta:
        model = ApprovalDecision
        fields = ["id", "decision", "channel", "approver", "approver_name", "reason", "decided_at"]
        read_only_fields = fields


class ApprovalRequestSerializer(serializers.ModelSerializer):
    status = serializers.SerializerMethodField(
        help_text="pending, approved, declined, used, cancelled or expired"
    )
    action_label = serializers.SerializerMethodField()
    requested_by_name = serializers.CharField(
        source="requested_by.user.display_name", default=None, read_only=True
    )
    register_name = serializers.CharField(source="register.name", default=None, read_only=True)
    branch_name = serializers.CharField(source="branch.name", default=None, read_only=True)
    decisions = DecisionSerializer(many=True, read_only=True)

    class Meta:
        model = ApprovalRequest
        fields = [
            "id",
            "action",
            "action_label",
            "status",
            "requested_by",
            "requested_by_name",
            "branch",
            "branch_name",
            "register",
            "register_name",
            "amount",
            "currency",
            "target_type",
            "target_id",
            "summary",
            "before",
            "after",
            "reason",
            "created_at",
            "expires_at",
            "decided_at",
            "used_at",
            "decisions",
        ]
        read_only_fields = fields

    def get_status(self, obj) -> str:
        return services.effective_status(obj)

    def get_action_label(self, obj) -> str:
        return services.label(obj.action)


class CreateRequestSerializer(serializers.Serializer):
    action = serializers.ChoiceField(choices=list(services.DEFAULT_POLICIES))
    summary = serializers.CharField(max_length=200)
    amount = serializers.DecimalField(
        max_digits=18, decimal_places=4, required=False, allow_null=True
    )
    branch_id = serializers.UUIDField(required=False, allow_null=True)
    register_id = serializers.UUIDField(required=False, allow_null=True)
    target_type = serializers.CharField(max_length=40, required=False, allow_blank=True)
    target_id = serializers.CharField(max_length=64, required=False, allow_blank=True)
    before = serializers.DictField(required=False)
    after = serializers.DictField(required=False)
    reason = serializers.CharField(max_length=200, required=False, allow_blank=True)


class CreateResultSerializer(serializers.Serializer):
    required = serializers.BooleanField()
    request = ApprovalRequestSerializer(allow_null=True)


class PinApprovalSerializer(serializers.Serializer):
    approver_id = serializers.UUIDField()
    pin = serializers.CharField(max_length=10, trim_whitespace=True)
    reason = serializers.CharField(max_length=200, required=False, allow_blank=True)


class DecideSerializer(serializers.Serializer):
    decision = serializers.ChoiceField(choices=ApprovalDecision.Decision.values)
    reason = serializers.CharField(max_length=200, required=False, allow_blank=True)


class ApproverSerializer(serializers.Serializer):
    membership_id = serializers.UUIDField()
    name = serializers.CharField()
    has_pin = serializers.BooleanField()


class ApprovalRequestViewSet(
    mixins.ListModelMixin, mixins.RetrieveModelMixin, viewsets.GenericViewSet
):
    """Approval requests (step 4.2). A till asks; a supervisor or manager approves with their
    PIN on that till or from their own device. Requests are short-lived and used once.
    The PIN step is ApprovePinView (it must commit wrong tries)."""

    serializer_class = ApprovalRequestSerializer
    isolation_model = ApprovalRequest
    pagination_ordering = "-created_at"
    required_permissions = {
        "list": "approvals.request.view",
        "retrieve": AUTHENTICATED,  # the asker polls their own; others need view (below)
        "create": "approvals.request.create",
        "approvers": "approvals.request.create",
        "decide": "approvals.request.approve",
        "cancel": "approvals.request.create",
    }

    def get_queryset(self):
        if getattr(self, "swagger_fake_view", False):
            return ApprovalRequest.all_tenants.none()
        qs = ApprovalRequest.objects.select_related(
            "requested_by__user", "branch", "register"
        ).prefetch_related("decisions__approver__user")
        actor = get_actor(self.request)
        if self.action == "retrieve":
            if not check(actor, "approvals.request.view") and not check(
                actor, "approvals.request.approve"
            ):
                return qs.filter(requested_by=actor)
            return qs
        targets = scope_targets(actor, "approvals.request.view")
        if targets is not None:
            branch_ids, register_ids = targets
            qs = qs.filter(Q(branch_id__in=branch_ids) | Q(register_id__in=register_ids))
        params = self.request.query_params
        if params.get("status") == "pending":
            qs = qs.filter(status=ApprovalRequest.Status.PENDING, expires_at__gt=timezone.now())
        elif params.get("status"):
            qs = qs.filter(status=params["status"])
        if params.get("action"):
            qs = qs.filter(action=params["action"])
        return qs

    @extend_schema(
        parameters=[
            OpenApiParameter(
                "status",
                str,
                enum=[*ApprovalRequest.Status.values],
                description="pending = not expired",
            ),
            OpenApiParameter("action", str),
        ]
    )
    def list(self, request, *args, **kwargs):
        return super().list(request, *args, **kwargs)

    @extend_schema(
        request=CreateRequestSerializer,
        responses={200: CreateResultSerializer, 201: CreateResultSerializer},
    )
    def create(self, request):
        data = CreateRequestSerializer(data=request.data)
        data.is_valid(raise_exception=True)
        created, _policy = services.create_request(
            actor=get_actor(request), device=request.auth.device, **data.validated_data
        )
        if created is None:
            return Response({"required": False, "request": None})
        return Response(
            {"required": True, "request": ApprovalRequestSerializer(created).data},
            status=status.HTTP_201_CREATED,
        )

    @extend_schema(responses=ApproverSerializer(many=True))
    @action(detail=True, methods=["get"])
    def approvers(self, request, pk=None):
        """Who can approve this on the asking till: pick a name, then they type their PIN."""
        req = services.get_request(pk)
        rows = services.approvers_for(req)
        return Response(
            [
                {
                    "membership_id": str(r["membership"].id),
                    "name": r["membership"].user.display_name,
                    "has_pin": r["has_pin"],
                }
                for r in rows
            ]
        )

    @extend_schema(request=DecideSerializer, responses=ApprovalRequestSerializer)
    @action(detail=True, methods=["post"])
    def decide(self, request, pk=None):
        services.get_request(pk)  # another business's id is "not found", before validation
        data = DecideSerializer(data=request.data)
        data.is_valid(raise_exception=True)
        decided = services.decide_remote(
            pk,
            approver=get_actor(request),
            decision=data.validated_data["decision"],
            device=request.auth.device,
            reason=data.validated_data.get("reason", ""),
        )
        return Response(ApprovalRequestSerializer(decided).data)

    @extend_schema(request=None, responses=ApprovalRequestSerializer)
    @action(detail=True, methods=["post"])
    def cancel(self, request, pk=None):
        cancelled = services.cancel(pk, actor=get_actor(request))
        return Response(ApprovalRequestSerializer(cancelled).data)


@method_decorator(transaction.non_atomic_requests, name="dispatch")
class ApprovePinView(APIView):
    """A manager types their PIN on the till that asked (D13). Not wrapped in the request
    transaction: a wrong PIN must be counted even though an error is returned, so the service
    commits on its own and raises afterwards."""

    isolation_model = ApprovalRequest
    required_permissions = {"POST": "approvals.request.create"}

    @extend_schema(request=PinApprovalSerializer, responses=ApprovalRequestSerializer)
    def post(self, request, pk):
        services.get_request(pk)  # another business's id is "not found", before validation
        data = PinApprovalSerializer(data=request.data)
        data.is_valid(raise_exception=True)
        decided = services.approve_with_pin(
            pk,
            approver_id=data.validated_data["approver_id"],
            pin=data.validated_data["pin"],
            device=request.auth.device,
            reason=data.validated_data.get("reason", ""),
        )
        return Response(ApprovalRequestSerializer(decided).data)


class PolicySerializer(serializers.Serializer):
    action = serializers.CharField(read_only=True)
    label = serializers.SerializerMethodField()
    is_active = serializers.BooleanField(required=False)
    threshold_amount = serializers.DecimalField(
        max_digits=18, decimal_places=4, required=False, allow_null=True
    )
    threshold_percent = serializers.DecimalField(
        max_digits=5,
        decimal_places=2,
        required=False,
        allow_null=True,
        help_text="Stocktakes: approval when more than this share of counted items differ",
    )
    grace_minutes = serializers.IntegerField(required=False, allow_null=True, min_value=0)
    allow_offline = serializers.BooleanField(required=False)
    offline_possible = serializers.SerializerMethodField(
        help_text="Whether this action can ever be approved on a till without internet"
    )
    has_percent = serializers.SerializerMethodField(
        help_text="Whether this rule has a percentage threshold"
    )
    approver_permission = serializers.CharField(read_only=True)
    # Step 5.2: waiting times in minutes. Read: the value in force (the default until
    # changed). Write: a number, or null to go back to the default.
    pending_minutes = serializers.IntegerField(required=False, allow_null=True, min_value=1)
    approved_minutes = serializers.IntegerField(required=False, allow_null=True, min_value=1)

    def to_representation(self, instance):
        data = super().to_representation(instance)
        for key in ("pending_minutes", "approved_minutes"):
            data[key] = services.wait_minutes(instance.action, key)
            data[f"{key}_default"] = services.default_minutes(instance.action, key)
        data["has_grace"] = services.DEFAULT_POLICIES[instance.action]["grace_minutes"] is not None
        data["approver_roles"] = services.approver_roles(instance.action)
        return data

    def get_label(self, obj) -> str:
        return services.label(obj.action)

    def get_offline_possible(self, obj) -> bool:
        return obj.action in services.OFFLINE_CAPABLE

    def get_has_percent(self, obj) -> bool:
        return services.DEFAULT_POLICIES[obj.action].get("threshold_percent") is not None


class PolicyListView(APIView):
    """When refunds and voids need approval (step 4.2). Defaults until first changed."""

    required_permissions = {"GET": "approvals.request.view"}

    @extend_schema(responses=PolicySerializer(many=True))
    def get(self, request):
        return Response(PolicySerializer(services.list_policies(), many=True).data)


class PolicyDetailView(APIView):
    required_permissions = {"PATCH": "approvals.policy.manage"}

    @extend_schema(request=PolicySerializer, responses=PolicySerializer)
    def patch(self, request, action_code):
        data = PolicySerializer(data=request.data, partial=True)
        data.is_valid(raise_exception=True)
        policy = services.update_policy(
            action_code, actor=get_actor(request), **data.validated_data
        )
        return Response(PolicySerializer(policy).data)


class PinStatusSerializer(serializers.Serializer):
    has_pin = serializers.BooleanField()
    locked_until = serializers.DateTimeField(allow_null=True)
    can_approve = serializers.BooleanField()


class SetPinSerializer(serializers.Serializer):
    pin = serializers.CharField(max_length=10)
    password = serializers.CharField(trim_whitespace=False)


class MyPinView(APIView):
    """One's own approval PIN (D13). Setting it needs the account password."""

    required_permissions = {"GET": AUTHENTICATED, "PUT": AUTHENTICATED}

    @extend_schema(responses=PinStatusSerializer)
    def get(self, request):
        return Response(PinStatusSerializer(services.pin_status(get_actor(request))).data)

    @extend_schema(
        request=SetPinSerializer,
        responses=PinStatusSerializer,
    )
    def put(self, request):
        data = SetPinSerializer(data=request.data)
        data.is_valid(raise_exception=True)
        member = get_actor(request)
        services.set_pin(member, **data.validated_data)
        return Response(PinStatusSerializer(services.pin_status(member)).data)


class DiscountLimitSerializer(serializers.Serializer):
    role_id = serializers.UUIDField(read_only=True)
    role_name = serializers.CharField(read_only=True)
    max_percent = serializers.DecimalField(
        max_digits=5, decimal_places=2, allow_null=True, min_value=0, max_value=100
    )


def _limit_row(role, percent):
    return {"role_id": role.id, "role_name": role.name, "max_percent": percent}


class DiscountLimitListView(APIView):
    """How much discount each role may give without approval (step 4.3, D5)."""

    required_permissions = {"GET": "approvals.request.view"}

    @extend_schema(responses=DiscountLimitSerializer(many=True))
    def get(self, request):
        rows = [_limit_row(role, percent) for role, percent in services.discount_limits()]
        return Response(DiscountLimitSerializer(rows, many=True).data)


class DiscountLimitDetailView(APIView):
    isolation_model = Role
    required_permissions = {"PATCH": "approvals.policy.manage"}

    @extend_schema(request=DiscountLimitSerializer, responses=DiscountLimitSerializer)
    def patch(self, request, role_id):
        data = DiscountLimitSerializer(data=request.data)
        data.is_valid(raise_exception=True)
        role, percent = services.set_discount_limit(
            role_id, actor=get_actor(request), percent=data.validated_data["max_percent"]
        )
        return Response(DiscountLimitSerializer(_limit_row(role, percent)).data)


class OfflineKeySerializer(serializers.ModelSerializer):
    name = serializers.CharField(source="membership.user.display_name", read_only=True)
    membership_id = serializers.UUIDField(source="membership.id", read_only=True)
    device_id = serializers.UUIDField(source="device.id", read_only=True)
    device_name = serializers.CharField(source="device.label", default=None, read_only=True)
    register_name = serializers.CharField(
        source="device.register.name", default=None, read_only=True
    )

    class Meta:
        model = ApprovalDelegation
        fields = [
            "id",
            "membership_id",
            "name",
            "device_id",
            "device_name",
            "register_name",
            "algorithm",
            "actions",
            "limits",
            "created_at",
            "expires_at",
        ]
        read_only_fields = fields


class CreateOfflineKeySerializer(serializers.Serializer):
    approver_id = serializers.UUIDField()
    pin = serializers.CharField(max_length=10, trim_whitespace=True)
    public_key = serializers.CharField(max_length=100)
    algorithm = serializers.ChoiceField(choices=ApprovalDelegation.Algorithm.values)


@method_decorator(transaction.non_atomic_requests, name="dispatch")
class OfflineKeyListView(APIView):
    """Offline approval keys (step 4.5, ADR-038). POST: a manager types their PIN on this till
    so it can approve for them without internet; the till sends the public half of a key it
    made. Not wrapped in the request transaction: a wrong PIN must be counted. GET: keys still
    usable, all of them for those who manage approval rules, else one's own."""

    required_permissions = {"GET": AUTHENTICATED, "POST": "approvals.request.create"}

    @extend_schema(responses=OfflineKeySerializer(many=True))
    def get(self, request):
        rows = services.list_delegations(get_actor(request))
        return Response(OfflineKeySerializer(rows, many=True).data)

    @extend_schema(request=CreateOfflineKeySerializer, responses={201: OfflineKeySerializer})
    def post(self, request):
        data = CreateOfflineKeySerializer(data=request.data)
        data.is_valid(raise_exception=True)
        delegation = services.create_delegation(
            actor=get_actor(request), device=request.auth.device, **data.validated_data
        )
        return Response(OfflineKeySerializer(delegation).data, status=status.HTTP_201_CREATED)


class OfflineKeyRevokeView(APIView):
    """Remove an offline key: by its manager, by someone who manages approval rules, or from
    the till that holds it. Records signed with it that arrive later are flagged."""

    isolation_model = ApprovalDelegation
    required_permissions = {"POST": AUTHENTICATED}

    @extend_schema(request=None, responses={204: None})
    def post(self, request, pk):
        services.revoke_delegation(pk, actor=get_actor(request), device=request.auth.device)
        return Response(status=status.HTTP_204_NO_CONTENT)
