from django.conf import settings
from django.db import transaction
from django.db.models import Q
from django.utils.decorators import method_decorator
from drf_spectacular.utils import OpenApiParameter, extend_schema, inline_serializer
from rest_framework import mixins, serializers, status, viewsets
from rest_framework.decorators import action
from rest_framework.response import Response
from rest_framework.throttling import ScopedRateThrottle
from rest_framework.views import APIView

from apps.organisations import services as org_services
from apps.platform_core.context import tenant_context
from apps.platform_core.errors import PROBLEM_CONTENT_TYPE, PermissionDeniedError
from apps.platform_core.policy import PUBLIC, get_actor, scope_branch_ids, scope_targets

from .. import providers, services
from ..models import PaymentAttempt, ProviderAccount, ProviderRefund


def webhook_path(account):
    return f"/api/v1/payments/webhooks/{account.provider}/{account.pk}"


class ProviderAccountSerializer(serializers.ModelSerializer):
    provider_name = serializers.SerializerMethodField()
    webhook_path = serializers.SerializerMethodField(
        help_text="Paste this address (after the server's https://name) into the provider's "
        "dashboard as the webhook URL."
    )

    class Meta:
        model = ProviderAccount
        fields = [
            "id",
            "provider",
            "provider_name",
            "mode",
            "display_name",
            "credentials_hint",
            "key_source",
            "status",
            "webhook_path",
            "last_checked_at",
            "last_check_ok",
            "last_check_message",
            "created_at",
        ]
        read_only_fields = fields

    def get_provider_name(self, obj) -> str:
        adapter = providers.get(obj.provider)
        return adapter.name if adapter else obj.provider

    def get_webhook_path(self, obj) -> str:
        return webhook_path(obj)


class ProviderAccountCreateSerializer(serializers.Serializer):
    provider = serializers.CharField(max_length=30)
    mode = serializers.ChoiceField(choices=ProviderAccount.Mode.choices, required=False)
    display_name = serializers.CharField(max_length=80, required=False, allow_blank=True)
    credentials = serializers.DictField(
        child=serializers.CharField(max_length=500, trim_whitespace=True),
        write_only=True,
        required=False,
        help_text="The provider's keys. Saved encrypted and never shown again.",
    )
    use_server_key = serializers.BooleanField(
        required=False,
        default=False,
        help_text="Use the key set in this server's environment instead of typing one. Only on "
        "a dedicated or local server.",
    )
    password = serializers.CharField(
        write_only=True,
        trim_whitespace=False,
        help_text="The owner's own password, asked again before any key is accepted.",
    )

    def validate(self, attrs):
        if not attrs.get("use_server_key") and not (attrs.get("mode") and attrs.get("credentials")):
            raise serializers.ValidationError(
                "Send the mode and the keys, or use the server's key."
            )
        return attrs


class ProviderAccountUpdateSerializer(serializers.Serializer):
    display_name = serializers.CharField(max_length=80, required=False)
    status = serializers.ChoiceField(choices=ProviderAccount.Status.choices, required=False)
    credentials = serializers.DictField(
        child=serializers.CharField(max_length=500, trim_whitespace=True),
        required=False,
        write_only=True,
        help_text="New keys, replacing the old ones. Needs `password`.",
    )
    password = serializers.CharField(
        required=False,
        write_only=True,
        trim_whitespace=False,
        help_text="The owner's own password; required when `credentials` is sent.",
    )


class KeyFieldSerializer(serializers.Serializer):
    name = serializers.CharField()
    label = serializers.CharField()
    required = serializers.BooleanField()
    help = serializers.CharField()


class ProviderChoiceSerializer(serializers.Serializer):
    code = serializers.CharField()
    name = serializers.CharField()
    modes = serializers.ListField(child=serializers.CharField())
    needs_email = serializers.BooleanField()
    server_key_mode = serializers.CharField(
        allow_null=True,
        help_text="test or live when this dedicated or local server has its own key for the "
        "provider; null otherwise (always null on a shared server).",
    )
    key_fields = KeyFieldSerializer(many=True)


def _server_key_mode(adapter, live_allowed):
    found = adapter.server_credentials() if services.server_key_allowed() else None
    if found is None or (found[1] == "live" and not live_allowed):
        return None
    return found[1]


@method_decorator(transaction.non_atomic_requests, name="dispatch")
class ProviderAccountViewSet(
    mixins.ListModelMixin, mixins.RetrieveModelMixin, viewsets.GenericViewSet
):
    """The business's own payment-provider accounts (step 6.1, D6-5: the owner only, and no
    other role can be given this permission). Keys are written, never read back: the API shows
    only a hint such as "…a1b2". Entering or replacing keys asks for the owner's password
    again and is rate limited."""

    serializer_class = ProviderAccountSerializer
    isolation_model = ProviderAccount
    pagination_class = None
    http_method_names = ["get", "post", "patch", "head", "options"]
    required_permissions = {
        "list": "payments.account.manage",
        "retrieve": "payments.account.manage",
        "create": "payments.account.manage",
        "partial_update": "payments.account.manage",
        "check": "payments.account.manage",
        "providers": "payments.account.manage",
    }

    def get_queryset(self):
        if getattr(self, "swagger_fake_view", False):
            return ProviderAccount.all_tenants.none()
        return ProviderAccount.objects.order_by("created_at")

    def get_throttles(self):
        # Guessing the password through this door gets nowhere: ten tries an hour.
        if self.action in ("create", "partial_update"):
            self.throttle_scope = "payment_account"
            return [ScopedRateThrottle()]
        return super().get_throttles()

    @extend_schema(request=ProviderAccountCreateSerializer, responses=ProviderAccountSerializer)
    def create(self, request):
        data = ProviderAccountCreateSerializer(data=request.data)
        data.is_valid(raise_exception=True)
        account = services.create_account(actor=get_actor(request), **data.validated_data)
        return Response(ProviderAccountSerializer(account).data, status=status.HTTP_201_CREATED)

    @extend_schema(request=ProviderAccountUpdateSerializer, responses=ProviderAccountSerializer)
    def partial_update(self, request, pk=None):
        account = self.get_object()
        data = ProviderAccountUpdateSerializer(data=request.data)
        data.is_valid(raise_exception=True)
        services.update_account(account, actor=get_actor(request), **data.validated_data)
        return Response(ProviderAccountSerializer(account).data)

    @extend_schema(request=None, responses=ProviderAccountSerializer)
    @action(detail=True, methods=["post"])
    def check(self, request, pk=None):
        """Ask the provider whether the keys work. Changes nothing else."""
        account = services.check_account(self.get_object(), actor=get_actor(request))
        return Response(ProviderAccountSerializer(account).data)

    @extend_schema(responses=ProviderChoiceSerializer(many=True))
    @action(detail=False, methods=["get"])
    def providers(self, request):
        """The providers this server can connect to, and the keys each one needs. Live mode
        is listed only where this server allows live payments (PAYMENTS_LIVE_ALLOWED)."""
        live = settings.PAYMENTS_LIVE_ALLOWED
        rows = [
            {
                "code": adapter.code,
                "name": adapter.name,
                "modes": [m for m in adapter.modes if live or m != "live"],
                "needs_email": adapter.needs_email,
                "server_key_mode": _server_key_mode(adapter, live),
                "key_fields": list(adapter.key_fields),
            }
            for adapter in providers.registry().values()
        ]
        return Response(ProviderChoiceSerializer(rows, many=True).data)


class PaymentAttemptSerializer(serializers.ModelSerializer):
    customer_phone = serializers.CharField(source="customer_phone_masked", read_only=True)
    checkout_url = serializers.SerializerMethodField(
        help_text="For a checkout link (channel `link`): the provider's page, shown as a QR "
        "code for the customer to open on their phone."
    )
    requested_by = serializers.CharField(
        source="membership.user.display_name", default=None, read_only=True
    )

    class Meta:
        model = PaymentAttempt
        fields = [
            "id",
            "account",
            "provider",
            "status",
            "message",
            "amount",
            "currency",
            "channel",
            "network",
            "customer_phone",
            "checkout_url",
            "paid_method",
            "refundable",
            "sale_id",
            "reference",
            "provider_reference",
            "verification_source",
            "verified_at",
            "confirmed_amount",
            "confirmed_currency",
            "provider_fee",
            "branch",
            "register",
            "requested_by",
            "requested_at",
            "till_timeout_at",
            "last_checked_at",
        ]
        read_only_fields = fields

    def get_checkout_url(self, obj) -> str:
        return str((obj.provider_data or {}).get("checkout_url") or "")

    refundable = serializers.SerializerMethodField(
        help_text="What can still be refunded through the provider (step 6.4)."
    )

    def get_refundable(self, obj) -> str:
        return str(services.refundable(obj))


class PaymentRequestSerializer(serializers.Serializer):
    id = serializers.UUIDField(help_text="Made on the till; asking again with it asks once.")
    register = serializers.UUIDField()
    sale_id = serializers.UUIDField(required=False, allow_null=True)
    amount = serializers.CharField(max_length=30)
    channel = serializers.CharField(
        max_length=20, help_text="momo, or link: a checkout page shown as a QR code (step 6.3)."
    )
    network = serializers.CharField(max_length=20, required=False, allow_blank=True, default="")
    phone = serializers.CharField(
        max_length=30, write_only=True, required=False, allow_blank=True, default=""
    )
    customer_email = serializers.EmailField(
        required=False,
        allow_blank=True,
        write_only=True,
        help_text="Only if the customer has one; Paystack needs it (S9). Never stored here.",
    )


class RefundNotUsedSerializer(serializers.Serializer):
    amount = serializers.CharField(max_length=30)
    reason = serializers.CharField(max_length=200)


class RefundNoteSerializer(serializers.Serializer):
    note = serializers.CharField(max_length=200)


class ProviderRefundSerializer(serializers.ModelSerializer):
    payment = serializers.UUIDField(source="attempt_id", read_only=True)
    payment_reference = serializers.CharField(source="attempt.reference", read_only=True)
    payment_amount = serializers.DecimalField(
        source="attempt.confirmed_amount", max_digits=18, decimal_places=4, read_only=True
    )
    requested_by_name = serializers.CharField(
        source="requested_by.user.display_name", default=None, read_only=True
    )
    approved_by_name = serializers.CharField(
        source="approved_by.user.display_name", default=None, read_only=True
    )

    class Meta:
        model = ProviderRefund
        fields = [
            "id",
            "payment",
            "payment_reference",
            "payment_amount",
            "provider",
            "reference",
            "provider_refund_id",
            "source",
            "status",
            "message",
            "amount",
            "currency",
            "reason",
            "branch",
            "sale_id",
            "reversal_id",
            "sale_refund_id",
            "requested_by",
            "requested_by_name",
            "approval_ids",
            "approved_by",
            "approved_by_name",
            "decided_by",
            "decision_note",
            "requested_at",
            "sent_at",
            "finished_at",
            "last_checked_at",
        ]
        read_only_fields = fields


class PaymentAttemptViewSet(
    mixins.ListModelMixin, mixins.RetrieveModelMixin, viewsets.GenericViewSet
):
    """Payments asked of the provider (step 6.1, doc 21 §5.2–5.3).

    - POST asks the customer to pay (`payments.gateway.use`).
    - GET one is what the till asks every few seconds: while the payment is open it also checks
      with the provider (at most every 3 seconds per payment).
    - The list is for reconciliation (`payments.reconciliation.view`, step 6.5).
    """

    serializer_class = PaymentAttemptSerializer
    isolation_model = PaymentAttempt
    pagination_ordering = "-requested_at"
    http_method_names = ["get", "post", "head", "options"]
    required_permissions = {
        "list": "payments.reconciliation.view",
        "retrieve": "payments.gateway.use",
        "create": "payments.gateway.use",
        "cancel": "payments.gateway.use",
        "check": "payments.reconciliation.view",
        "refund": "payments.refund.manage",
    }

    def get_queryset(self):
        if getattr(self, "swagger_fake_view", False):
            return PaymentAttempt.all_tenants.none()
        qs = PaymentAttempt.objects.select_related("membership__user")
        code = self.required_permissions.get(self.action, "payments.reconciliation.view")
        targets = scope_targets(get_actor(self.request), code)
        if targets is not None:
            branch_ids, register_ids = targets

            qs = qs.filter(Q(branch_id__in=branch_ids) | Q(register_id__in=register_ids))
        if self.action == "list" and self.request.query_params.get("status"):
            qs = qs.filter(status=self.request.query_params["status"])
        return qs

    @extend_schema(parameters=[OpenApiParameter("status", str, enum=PaymentAttempt.Status.values)])
    def list(self, request, *args, **kwargs):
        return super().list(request, *args, **kwargs)

    def retrieve(self, request, pk=None):
        attempt = services.check_now(self.get_object())
        return Response(PaymentAttemptSerializer(attempt).data)

    @extend_schema(
        request=PaymentRequestSerializer,
        responses={201: PaymentAttemptSerializer, 200: PaymentAttemptSerializer},
    )
    def create(self, request):
        data = PaymentRequestSerializer(data=request.data)
        data.is_valid(raise_exception=True)
        values = dict(data.validated_data)
        attempt, created = services.request_payment(
            actor=get_actor(request),
            device=request.auth.device,
            attempt_id=values.pop("id"),
            register_id=values.pop("register"),
            **values,
        )
        return Response(
            PaymentAttemptSerializer(attempt).data,
            status=status.HTTP_201_CREATED if created else status.HTTP_200_OK,
        )

    @extend_schema(request=None, responses=PaymentAttemptSerializer)
    @action(detail=True, methods=["post"])
    def cancel(self, request, pk=None):
        """The cashier stops waiting. A customer who pays anyway still shows up."""
        attempt = services.cancel(self.get_object(), actor=get_actor(request))
        return Response(PaymentAttemptSerializer(attempt).data)

    @extend_schema(request=None, responses=PaymentAttemptSerializer)
    @action(detail=True, methods=["post"])
    def check(self, request, pk=None):
        """Check now (step 6.5): ask the provider about a payment still waiting."""
        attempt = services.check_now(self.get_object())
        return Response(PaymentAttemptSerializer(attempt).data)

    @extend_schema(request=RefundNotUsedSerializer, responses={201: ProviderRefundSerializer})
    @action(detail=True, methods=["post"])
    def refund(self, request, pk=None):
        """Refund a payment that is on no sale through the provider (step 6.4, §5.5). A
        payment on a sale is refunded by a void or return at the till instead."""
        attempt = self.get_object()  # another business's payment is 404 whatever the body
        data = RefundNotUsedSerializer(data=request.data)
        data.is_valid(raise_exception=True)
        refund = services.refund_not_used(
            attempt.pk, actor=get_actor(request), **data.validated_data
        )
        return Response(ProviderRefundSerializer(refund).data, status=status.HTTP_201_CREATED)


class ProviderRefundViewSet(
    mixins.ListModelMixin, mixins.RetrieveModelMixin, viewsets.GenericViewSet
):
    """Refunds through the provider (step 6.4, doc 21 §5.4). Made by voids and returns at a
    till (sync) or by a manager for a payment on no sale. Opening one asks the provider where it
    stands (at most every 3 seconds). Managers approve refunds the approval rules held back,
    and close ones that will not go through the provider."""

    serializer_class = ProviderRefundSerializer
    isolation_model = ProviderRefund
    pagination_ordering = "-requested_at"
    http_method_names = ["get", "post", "head", "options"]
    required_permissions = {
        "list": "payments.reconciliation.view",
        "retrieve": "payments.reconciliation.view",
        "approve": "payments.refund.manage",
        "close": "payments.refund.manage",
    }

    def get_queryset(self):
        if getattr(self, "swagger_fake_view", False):
            return ProviderRefund.all_tenants.none()
        qs = ProviderRefund.objects.select_related(
            "attempt", "requested_by__user", "approved_by__user"
        )
        code = self.required_permissions.get(self.action, "payments.reconciliation.view")
        branch_ids = scope_branch_ids(get_actor(self.request), code)
        if branch_ids is not None:
            qs = qs.filter(branch_id__in=branch_ids)
        params = self.request.query_params
        if self.action == "list" and params.get("status"):
            qs = qs.filter(status=params["status"])
        if self.action == "list" and params.get("sale"):
            qs = qs.filter(sale_id=params["sale"])
        return qs

    @extend_schema(
        parameters=[
            OpenApiParameter("status", str, enum=ProviderRefund.Status.values),
            OpenApiParameter("sale", str, description="Refunds of this sale"),
        ]
    )
    def list(self, request, *args, **kwargs):
        return super().list(request, *args, **kwargs)

    def retrieve(self, request, pk=None):
        refund = services.advance_refund(self.get_object().pk)
        return Response(ProviderRefundSerializer(refund).data)

    @extend_schema(request=None, responses=ProviderRefundSerializer)
    @action(detail=True, methods=["post"])
    def approve(self, request, pk=None):
        """Approve a refund the void's or return's approval rules held back; it is then sent.
        Never by the person who asked for it."""
        refund = services.approve_refund(self.get_object().pk, actor=get_actor(request))
        return Response(ProviderRefundSerializer(refund).data)

    @extend_schema(request=RefundNoteSerializer, responses=ProviderRefundSerializer)
    @action(detail=True, methods=["post"])
    def close(self, request, pk=None):
        """Close a refund waiting for approval, or one that failed, that will not go through
        the provider (say what happens instead). It is never shown as refunded."""
        found = self.get_object()  # another business's refund is 404 whatever the body
        data = RefundNoteSerializer(data=request.data)
        data.is_valid(raise_exception=True)
        refund = services.cancel_refund(
            found.pk, actor=get_actor(request), note=data.validated_data["note"]
        )
        return Response(ProviderRefundSerializer(refund).data)


class SettlementFetchSerializer(serializers.Serializer):
    date_from = serializers.DateField()
    date_to = serializers.DateField()


class SettlementFetchView(APIView):
    """Copy what the provider says it paid into the business's account between two dates
    (step 6.5). Settlements mix every branch's payments, so this needs access to the whole
    business. Our payments are never changed; differences are listed in the reports."""

    required_permissions = {"POST": "payments.reconciliation.view"}

    @extend_schema(
        request=SettlementFetchSerializer,
        responses=inline_serializer(
            "SettlementsFetched",
            {
                "new": serializers.IntegerField(),
                "changed": serializers.IntegerField(),
                "unchanged": serializers.IntegerField(),
                "errors": serializers.ListField(child=serializers.CharField()),
            },
        ),
    )
    def post(self, request):
        actor = get_actor(request)
        if scope_branch_ids(actor, "payments.reconciliation.view") is not None:
            raise PermissionDeniedError(
                "Settlements cover the whole business; this needs access to all of it.",
                code="whole_business_only",
            )
        data = SettlementFetchSerializer(data=request.data)
        data.is_valid(raise_exception=True)
        dates = data.validated_data
        counts = services.fetch_settlements(
            actor=actor, since=dates["date_from"], until=dates["date_to"]
        )
        return Response(counts)


def _problem(status_code, code, title):
    return Response(
        {"type": "about:blank", "title": title, "status": status_code, "code": code},
        status=status_code,
        content_type=PROBLEM_CONTENT_TYPE,
    )


@method_decorator(transaction.non_atomic_requests, name="dispatch")
class PaymentWebhookView(APIView):
    """Where the provider sends events (doc 21 §5.8). Public, but nothing it says is believed:
    the event is stored raw first (committed on its own), its signature is checked, and only
    the server's own check with the provider moves a payment. Not wrapped in the request
    transaction, so a stored event survives whatever happens next."""

    authentication_classes = []
    required_permissions = {"POST": PUBLIC}
    throttle_classes = [ScopedRateThrottle]
    throttle_scope = "payment_webhook"

    @extend_schema(
        request=None,
        responses=inline_serializer("WebhookReceived", {"received": serializers.BooleanField()}),
        auth=[],
    )
    def post(self, request, provider, account_id):
        body = request.body  # the raw bytes the signature covers; never request.data
        if len(body) > services.MAX_WEBHOOK_BYTES:
            return _problem(413, "payload_too_large", "The event is too large.")
        account = services.find_account_for_webhook(provider, account_id)
        if org_services.get_tenant(account.tenant_id).status == "write_frozen":
            # Not stored (step 9.3): the provider sends it again, and the new server asks the
            # provider about every payment still unfinished.
            return _problem(503, "tenant_write_frozen", "The business is being moved.")
        with tenant_context(account.tenant_id):
            event = services.receive_webhook(account, body=body, headers=request.headers)
        if not event.signature_valid:
            return _problem(401, "webhook_signature_invalid", "The signature does not match.")
        return Response({"received": True})
