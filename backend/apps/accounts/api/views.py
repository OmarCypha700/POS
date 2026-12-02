from django.db import transaction
from django.utils.decorators import method_decorator
from drf_spectacular.utils import extend_schema
from rest_framework import mixins, serializers, status, viewsets
from rest_framework.decorators import action
from rest_framework.exceptions import PermissionDenied
from rest_framework.response import Response
from rest_framework.throttling import ScopedRateThrottle
from rest_framework.views import APIView

from apps.organisations import services as org_services
from apps.organisations.models import Register
from apps.platform_core.fields import ScopedPrimaryKeyRelatedField
from apps.platform_core.policy import (
    AUTHENTICATED,
    PUBLIC,
    check,
    effective_permissions,
    get_actor,
    scope_branch_ids,
)

from .. import services
from ..models import Device


class DeviceInfoSerializer(serializers.Serializer):
    installation_id = serializers.UUIDField()
    platform = serializers.ChoiceField(choices=Device.Platform.choices)
    label = serializers.CharField(max_length=100, required=False, allow_blank=True)
    register_id = serializers.UUIDField(required=False, allow_null=True)
    app_version = serializers.CharField(max_length=50, required=False, allow_blank=True)


class TokenPairSerializer(serializers.Serializer):
    access_token = serializers.CharField()
    access_expires_at = serializers.DateTimeField()
    refresh_token = serializers.CharField()
    refresh_expires_at = serializers.DateTimeField()
    device_id = serializers.UUIDField()
    membership_id = serializers.UUIDField()
    tenant_id = serializers.UUIDField()


class LoginSerializer(serializers.Serializer):
    identifier = serializers.CharField(help_text="Email address or phone number")
    password = serializers.CharField(trim_whitespace=False)
    organisation_id = serializers.UUIDField(required=False, allow_null=True)
    device = DeviceInfoSerializer()


class AuthThrottleMixin:
    throttle_classes = [ScopedRateThrottle]
    throttle_scope = "auth"


class LoginView(AuthThrottleMixin, APIView):
    authentication_classes = []
    required_permissions = {"POST": PUBLIC}

    @extend_schema(request=LoginSerializer, responses=TokenPairSerializer, auth=[])
    def post(self, request):
        data = LoginSerializer(data=request.data)
        data.is_valid(raise_exception=True)
        tokens = services.login(**data.validated_data)
        return Response(TokenPairSerializer(tokens).data)


class RefreshSerializer(serializers.Serializer):
    refresh_token = serializers.CharField()


@method_decorator(transaction.non_atomic_requests, name="dispatch")
class RefreshView(AuthThrottleMixin, APIView):
    """Not wrapped in the request transaction: a detected token reuse must commit the
    session revocation even though the response is an error (see services.refresh)."""

    authentication_classes = []
    required_permissions = {"POST": PUBLIC}

    @extend_schema(request=RefreshSerializer, responses=TokenPairSerializer, auth=[])
    def post(self, request):
        data = RefreshSerializer(data=request.data)
        data.is_valid(raise_exception=True)
        tokens = services.refresh(data.validated_data["refresh_token"])
        return Response(TokenPairSerializer(tokens).data)


class LogoutView(APIView):
    required_permissions = {"POST": AUTHENTICATED}

    @extend_schema(request=None, responses={204: None})
    def post(self, request):
        services.logout(request.auth)
        return Response(status=status.HTTP_204_NO_CONTENT)


class MeSerializer(serializers.Serializer):
    user = serializers.DictField()
    membership_id = serializers.UUIDField()
    tenant_id = serializers.UUIDField()
    organisation = serializers.DictField()
    device = serializers.DictField()
    permissions = serializers.ListField(child=serializers.CharField())


class MeView(APIView):
    """Who am I: user, business, device and effective permissions (for UI gating only)."""

    required_permissions = {"GET": AUTHENTICATED}

    @extend_schema(responses=MeSerializer)
    def get(self, request):
        membership = get_actor(request)
        user = membership.user
        org = org_services.primary_organisation()
        device = request.auth.device
        return Response(
            {
                "user": {
                    "id": str(user.id),
                    "display_name": user.display_name,
                    "email": user.email,
                    "phone": user.phone,
                },
                "membership_id": str(membership.id),
                "tenant_id": str(membership.tenant_id),
                "organisation": {
                    "id": str(org.id),
                    "name": str(org),
                    "currency": org.currency,
                    "timezone": org.timezone,
                    # Receipt details (step 3.6), cached on the device for offline receipts.
                    "phone": org.phone,
                    "tin": org.tin,
                    "receipt_footer": org.receipt_footer,
                },
                "device": {
                    "id": str(device.id),
                    "platform": device.platform,
                    "register_id": str(device.register_id) if device.register_id else None,
                    # The till's branch: which stock to show and sell from.
                    "branch_id": str(device.register.branch_id) if device.register_id else None,
                    # Codes for offline receipt numbers (doc 11 §4.2).
                    "register_code": device.register.code if device.register_id else None,
                    "branch_code": device.register.branch.code if device.register_id else None,
                    "branch_name": device.register.branch.name if device.register_id else None,
                    "branch_address": device.register.branch.address if device.register_id else "",
                },
                "permissions": sorted(effective_permissions(membership)),
            }
        )


class DeviceSerializer(serializers.ModelSerializer):
    class Meta:
        model = Device
        fields = [
            "id",
            "installation_id",
            "register",
            "platform",
            "label",
            "status",
            "app_version",
            "last_seen_at",
            "registered_by",
            "revoked_at",
            "created_at",
        ]
        read_only_fields = fields


class DeviceViewSet(mixins.ListModelMixin, mixins.RetrieveModelMixin, viewsets.GenericViewSet):
    serializer_class = DeviceSerializer
    isolation_model = Device
    required_permissions = {
        "list": "accounts.device.view",
        "retrieve": "accounts.device.view",
        "revoke": "accounts.device.revoke",
    }

    def get_queryset(self):
        if getattr(self, "swagger_fake_view", False):
            return Device.all_tenants.none()
        qs = Device.objects.select_related("register").order_by("-created_at")
        branches = scope_branch_ids(get_actor(self.request), "accounts.device.view")
        if branches is not None:
            qs = qs.filter(register__branch_id__in=branches)
        return qs

    @extend_schema(request=None, responses=DeviceSerializer)
    @action(detail=True, methods=["post"])
    def revoke(self, request, pk=None):
        device = services.revoke_device(self.get_object(), actor=get_actor(request))
        return Response(DeviceSerializer(device).data)


class AssignRegisterSerializer(serializers.Serializer):
    register = ScopedPrimaryKeyRelatedField(Register)


class CurrentDeviceRegisterView(APIView):
    """Use the device making this request as the till for a register. The member must be
    allowed to sell at that register."""

    required_permissions = {"POST": AUTHENTICATED}

    @extend_schema(request=AssignRegisterSerializer, responses=DeviceSerializer)
    def post(self, request):
        data = AssignRegisterSerializer(data=request.data)
        data.is_valid(raise_exception=True)
        register = data.validated_data["register"]
        actor = get_actor(request)
        if not check(
            actor, "sales.sale.create", branch_id=register.branch_id, register_id=register.id
        ):
            raise PermissionDenied("You are not allowed to sell at this register.")
        device = services.assign_register(request.auth.device, register=register, actor=actor)
        return Response(DeviceSerializer(device).data)
