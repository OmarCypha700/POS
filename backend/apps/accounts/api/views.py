from django.db import transaction
from django.utils.decorators import method_decorator
from drf_spectacular.utils import PolymorphicProxySerializer, extend_schema
from rest_framework import mixins, serializers, status, viewsets
from rest_framework.decorators import action
from rest_framework.exceptions import PermissionDenied
from rest_framework.response import Response
from rest_framework.throttling import ScopedRateThrottle
from rest_framework.views import APIView

from apps.organisations import modules
from apps.organisations import services as org_services
from apps.organisations.models import Register
from apps.platform_core.fields import ScopedPrimaryKeyRelatedField
from apps.platform_core.me import sections as me_sections
from apps.platform_core.policy import (
    AUTHENTICATED,
    PUBLIC,
    check,
    effective_permissions,
    get_actor,
    permission_limit,
    scope_branch_ids,
)

from .. import services, two_step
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
    # Step 5.5: true = this session can only set up two-step sign-in, which the business
    # requires of this person.
    two_step_setup_required = serializers.BooleanField(default=False)
    # Step 9.2: signed in with a first password; only choosing their own is allowed.
    password_change_required = serializers.BooleanField(default=False)


class TwoStepChallengeSerializer(serializers.Serializer):
    """The password was right and the account has two-step sign-in: send the code with this
    challenge to /auth/login/two-step within 5 minutes."""

    two_step_required = serializers.BooleanField()
    challenge = serializers.CharField()
    challenge_expires_at = serializers.DateTimeField()


LOGIN_RESULT = PolymorphicProxySerializer(
    component_name="LoginResult",
    serializers=[TokenPairSerializer, TwoStepChallengeSerializer],
    resource_type_field_name=None,
)


class LoginSerializer(serializers.Serializer):
    identifier = serializers.CharField(help_text="Email address or phone number")
    password = serializers.CharField(trim_whitespace=False)
    organisation_id = serializers.UUIDField(required=False, allow_null=True)
    device = DeviceInfoSerializer()


class PasswordChangeSerializer(serializers.Serializer):
    current_password = serializers.CharField(trim_whitespace=False, write_only=True)
    new_password = serializers.CharField(trim_whitespace=False, write_only=True)

    def validate_new_password(self, value):
        from django.contrib.auth.password_validation import validate_password

        validate_password(value)
        return value


class AuthThrottleMixin:
    throttle_classes = [ScopedRateThrottle]
    throttle_scope = "auth"


@method_decorator(transaction.non_atomic_requests, name="dispatch")
class LoginView(AuthThrottleMixin, APIView):
    """Not wrapped in the request transaction: a wrong password must be counted (step 5.6)
    even though the answer is an error (see services.authenticate_credentials)."""

    authentication_classes = []
    required_permissions = {"POST": PUBLIC}

    @extend_schema(
        request=LoginSerializer,
        # Step 5.5 is paused: no challenge is ever returned while it is off.
        responses=LOGIN_RESULT if two_step.ENABLED else TokenPairSerializer,
        auth=[],
    )
    def post(self, request):
        data = LoginSerializer(data=request.data)
        data.is_valid(raise_exception=True)
        result = services.login(**data.validated_data)
        if result.get("two_step_required"):
            return Response(TwoStepChallengeSerializer(result).data)
        return Response(TokenPairSerializer(result).data)


class TwoStepLoginSerializer(serializers.Serializer):
    challenge = serializers.CharField()
    code = serializers.CharField(
        max_length=20, help_text="The 6-digit code from the app, or a recovery code"
    )


@method_decorator(transaction.non_atomic_requests, name="dispatch")
class TwoStepLoginView(AuthThrottleMixin, APIView):
    """The second step of signing in (step 5.5). Not in the request transaction: a wrong
    code must be counted even though the answer is an error."""

    authentication_classes = []
    required_permissions = {"POST": PUBLIC}

    @extend_schema(request=TwoStepLoginSerializer, responses=TokenPairSerializer, auth=[])
    def post(self, request):
        data = TwoStepLoginSerializer(data=request.data)
        data.is_valid(raise_exception=True)
        tokens = services.login_two_step(**data.validated_data)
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
    allowed_while_frozen = True
    allowed_during_two_step_setup = True
    allowed_during_password_change = True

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
    limits = serializers.DictField()
    approval_rules = serializers.DictField(required=False)
    # Step 9.4: the address the business has moved to, or "".
    moved_to = serializers.CharField(required=False, allow_blank=True)
    # Step 4.5: managers who can approve on this till without internet, and until when.
    offline_approvers = serializers.ListField(child=serializers.DictField(), required=False)
    # Step 6.3: {provider, name, mode, channels, needs_email, till_timeout_seconds}, or null
    # when the till may not ask for payments through a provider.
    payment_gateway = serializers.DictField(required=False, allow_null=True)
    # {what, at, by, by_me, mode} for owners: the latest change to the payment account in the
    # last week (connected, keys_replaced, changed); null when there was none or for others.
    payment_account_notice = serializers.DictField(required=False, allow_null=True)
    expiry_notice = serializers.DictField(required=False, allow_null=True)
    display_version = serializers.CharField(required=False)
    # Step 8.4: {state, plan, valid_until, grace_until}, or null where licences don't apply.
    licence = serializers.DictField(required=False, allow_null=True)
    # Step 5.5: {enabled, required, setup_required, recovery_codes_left}
    two_step = serializers.DictField()


def _discount_limit(membership, device):
    where = (
        {"branch_id": device.register.branch_id, "register_id": device.register_id}
        if device.register_id
        else {}
    )
    limit = permission_limit(membership, "sales.discount.give", "max_percent", **where)
    return None if limit is None else str(limit)


class MyPasswordView(AuthThrottleMixin, APIView):
    """Change my own password. My other sessions (other devices, other businesses) end; this
    one stays signed in."""

    required_permissions = {"POST": AUTHENTICATED}
    allowed_during_password_change = True

    @extend_schema(request=PasswordChangeSerializer, responses={204: None})
    def post(self, request):
        data = PasswordChangeSerializer(data=request.data)
        data.is_valid(raise_exception=True)
        services.change_own_password(
            membership=get_actor(request), token=request.auth, **data.validated_data
        )
        return Response(status=status.HTTP_204_NO_CONTENT)


class MeView(APIView):
    """Who am I: user, business, device and effective permissions (for UI gating only)."""

    required_permissions = {"GET": AUTHENTICATED}
    allowed_during_two_step_setup = True
    allowed_during_password_change = True

    @extend_schema(responses=MeSerializer)
    def get(self, request):
        membership = get_actor(request)
        user = membership.user
        org = org_services.primary_organisation()
        device = request.auth.device
        if request.auth.setup_only or user.must_change_password:
            # Only enough to set up two-step sign-in, or to choose a password: nothing about
            # the business.
            return Response(
                {
                    "user": _user(user),
                    "membership_id": str(membership.id),
                    "tenant_id": str(membership.tenant_id),
                    "organisation": {"id": str(org.id), "name": str(org)},
                    "device": {"id": str(device.id), "platform": device.platform},
                    "permissions": [],
                    "limits": {},
                    "two_step": two_step.status_for(membership, request.auth),
                }
            )
        return Response(
            {
                "user": _user(user),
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
                    # Till shifts (step 4.1); cached so the till asks for the float offline.
                    "shifts_on": org_services.shifts_on(org),
                    "require_shift_for_cash": org.require_shift_for_cash,
                    # Step M.1 (doc 27): the modules turned off; cached for offline too.
                    "modules_off": modules.turned_off_keys(org),
                    # Doc 30: said positively, so an app newer than its server shows nothing.
                    "batches_on": modules.is_on("batches", org),
                    "expiring_soon_days": org.expiring_soon_days,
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
                    # Step 7.3: the till's receipt paper width (doc 22 §5.5).
                    "receipt_paper": device.register.receipt_paper
                    if device.register_id
                    else "80mm",
                },
                # Without those of modules turned off (step M.1): screens and offline tills
                # show what this list allows.
                "permissions": sorted(
                    effective_permissions(membership) - modules.hidden_permissions(org)
                ),
                # Step 4.3: the largest discount (%) this person may give at this till without
                # approval; null = no limit. Cached so the till knows it offline.
                "limits": {"discount_percent": _discount_limit(membership, device)},
                # Sections from higher modules, e.g. approval_rules (step 4.4).
                **me_sections(membership, device),
                "moved_to": org_services.moved_to(membership.tenant_id),
                "two_step": two_step.status_for(membership, request.auth),
            }
        )


def _user(user):
    return {
        "id": str(user.id),
        "display_name": user.display_name,
        "email": user.email,
        "phone": user.phone,
    }


# ---------------------------------------------------------------- my two-step sign-in


class TwoStepPasswordSerializer(serializers.Serializer):
    password = serializers.CharField(trim_whitespace=False, write_only=True)


class TwoStepCodeSerializer(serializers.Serializer):
    code = serializers.CharField(max_length=20)


class TwoStepPasswordCodeSerializer(serializers.Serializer):
    password = serializers.CharField(trim_whitespace=False, write_only=True)
    code = serializers.CharField(
        max_length=20, help_text="The 6-digit code from the app, or a recovery code"
    )


class TwoStepSetupSerializer(serializers.Serializer):
    secret = serializers.CharField(help_text="The key to type into the app (base32)")
    otpauth_uri = serializers.CharField(help_text="The same key as a link, for a QR code")


class RecoveryCodesSerializer(serializers.Serializer):
    recovery_codes = serializers.ListField(child=serializers.CharField())


class TwoStepStatusSerializer(serializers.Serializer):
    enabled = serializers.BooleanField()
    required = serializers.BooleanField(help_text="The business requires it of this person")
    setup_required = serializers.BooleanField(help_text="This session can only set it up")
    recovery_codes_left = serializers.IntegerField()


class MyTwoStepView(APIView):
    """My two-step sign-in (step 5.5): on or off, required or not, recovery codes left."""

    required_permissions = {"GET": AUTHENTICATED}
    allowed_during_two_step_setup = True

    @extend_schema(responses=TwoStepStatusSerializer)
    def get(self, request):
        return Response(two_step.status_for(get_actor(request), request.auth))


class _TwoStepAction(AuthThrottleMixin, APIView):
    """Each change asks for the password (and, once on, a code), so a till left signed in
    cannot change it."""

    required_permissions = {"POST": AUTHENTICATED}
    allowed_during_two_step_setup = True

    def _data(self, serializer_class):
        data = serializer_class(data=self.request.data)
        data.is_valid(raise_exception=True)
        return data.validated_data


class MyTwoStepSetupView(_TwoStepAction):
    """Start setting up: a new key for the authenticator app (not on until confirmed)."""

    @extend_schema(request=TwoStepPasswordSerializer, responses=TwoStepSetupSerializer)
    def post(self, request):
        data = self._data(TwoStepPasswordSerializer)
        return Response(two_step.start_setup(get_actor(request), **data))


class MyTwoStepConfirmView(_TwoStepAction):
    """Finish setting up with the first code from the app; the recovery codes are shown once."""

    @extend_schema(request=TwoStepCodeSerializer, responses=RecoveryCodesSerializer)
    def post(self, request):
        codes = two_step.confirm_setup(get_actor(request), **self._data(TwoStepCodeSerializer))
        return Response({"recovery_codes": codes})


class MyRecoveryCodesView(_TwoStepAction):
    """New recovery codes; the old ones stop working."""

    @extend_schema(request=TwoStepPasswordCodeSerializer, responses=RecoveryCodesSerializer)
    def post(self, request):
        data = self._data(TwoStepPasswordCodeSerializer)
        codes = two_step.renew_recovery_codes(get_actor(request), **data)
        return Response({"recovery_codes": codes})


class MyTwoStepDisableView(_TwoStepAction):
    """Turn my two-step sign-in off (not while the business requires it of me)."""

    @extend_schema(request=TwoStepPasswordCodeSerializer, responses={204: None})
    def post(self, request):
        two_step.disable_own(get_actor(request), **self._data(TwoStepPasswordCodeSerializer))
        return Response(status=status.HTTP_204_NO_CONTENT)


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
