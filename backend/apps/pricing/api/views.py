from django.db.models import Count
from drf_spectacular.utils import extend_schema, inline_serializer
from rest_framework import mixins, serializers, status, viewsets
from rest_framework.decorators import action
from rest_framework.response import Response

from apps.platform_core.errors import DomainError, PermissionDeniedError
from apps.platform_core.policy import check, get_actor, module_turned_off

from .. import assistant, services
from ..models import PaymentFeeSchedule, PriceRecommendationLine, PriceRecommendationRun

MONEY = {"max_digits": 18, "decimal_places": 4}
RATE = {"max_digits": 7, "decimal_places": 4}


class FeeScheduleSerializer(serializers.ModelSerializer):
    stale = serializers.SerializerMethodField()

    class Meta:
        model = PaymentFeeSchedule
        fields = [
            "id",
            "provider",
            "method",
            "rate_percent",
            "fixed",
            "cap",
            "minimum",
            "currency",
            "effective_from",
            "effective_to",
            "source",
            "checked_on",
            "note",
            "stale",
            "created_at",
        ]
        read_only_fields = fields

    def get_stale(self, obj) -> bool:
        """Checked over 6 months ago: check it again with the provider."""
        return services.is_stale(obj)


class CreateFeeScheduleSerializer(serializers.Serializer):
    provider = serializers.CharField(max_length=30, required=False, allow_blank=True)
    method = serializers.ChoiceField(choices=PaymentFeeSchedule.Method.choices)
    rate_percent = serializers.DecimalField(**RATE)
    fixed = serializers.DecimalField(**MONEY, required=False, allow_null=True)
    cap = serializers.DecimalField(**MONEY, required=False, allow_null=True)
    minimum = serializers.DecimalField(**MONEY, required=False, allow_null=True)
    effective_from = serializers.DateField()
    effective_to = serializers.DateField(required=False, allow_null=True)
    source = serializers.CharField(max_length=300)
    checked_on = serializers.DateField()
    note = serializers.CharField(max_length=300, required=False, allow_blank=True)


class UpdateFeeScheduleSerializer(serializers.Serializer):
    effective_to = serializers.DateField(required=False, allow_null=True)
    note = serializers.CharField(max_length=300, required=False, allow_blank=True)


class MixPartSerializer(serializers.Serializer):
    schedule = serializers.UUIDField(required=False, allow_null=True)
    share_percent = serializers.DecimalField(**RATE)


class EstimateSerializer(serializers.Serializer):
    amount = serializers.DecimalField(**MONEY)
    mix = MixPartSerializer(many=True)


ESTIMATE = inline_serializer(
    "FeeEstimate",
    {
        "currency": serializers.CharField(),
        "amount": serializers.CharField(),
        "lines": inline_serializer(
            "FeeEstimateLine",
            {
                "schedule": serializers.UUIDField(allow_null=True),
                "share_percent": serializers.DecimalField(**RATE),
                "fee": serializers.CharField(),
                "fee_percent": serializers.CharField(allow_null=True),
            },
            many=True,
        ),
        "expected_fee": serializers.CharField(),
        "expected_fee_percent": serializers.CharField(allow_null=True),
        "price_to_keep_amount": serializers.CharField(),
    },
)


WAYS = inline_serializer(
    "FeeScheduleWay",
    {
        "provider": serializers.CharField(allow_blank=True),
        "name": serializers.CharField(),
        "methods": serializers.ListField(child=serializers.CharField()),
    },
    many=True,
)


class FeeScheduleViewSet(mixins.ListModelMixin, mixins.RetrieveModelMixin, viewsets.GenericViewSet):
    """The business's own payment fee schedules (step 6.6). We ship none: each one says where
    and when the business checked it. Fees never change once entered: end a schedule and
    enter a new one."""

    serializer_class = FeeScheduleSerializer
    isolation_model = PaymentFeeSchedule
    pagination_ordering = "-effective_from"
    required_permissions = {
        "list": services.MANAGE,
        "retrieve": services.MANAGE,
        "create": services.MANAGE,
        "partial_update": services.MANAGE,
        "estimate": services.MANAGE,
        "ways": services.MANAGE,
    }

    def get_queryset(self):
        if getattr(self, "swagger_fake_view", False):
            return PaymentFeeSchedule.all_tenants.none()
        return PaymentFeeSchedule.objects.all()

    @extend_schema(request=CreateFeeScheduleSerializer, responses={201: FeeScheduleSerializer})
    def create(self, request):
        data = CreateFeeScheduleSerializer(data=request.data)
        data.is_valid(raise_exception=True)
        schedule = services.create_schedule(actor=get_actor(request), **data.validated_data)
        return Response(FeeScheduleSerializer(schedule).data, status=status.HTTP_201_CREATED)

    @extend_schema(request=UpdateFeeScheduleSerializer, responses=FeeScheduleSerializer)
    def partial_update(self, request, pk=None):
        self.get_object()
        extra = sorted(set(request.data) - {"effective_to", "note"})
        if extra:  # said plainly rather than dropped: the fees themselves never change
            raise DomainError(
                "A schedule's fees cannot be changed. End it and enter a new one.",
                code="fee_schedule_fixed",
                extra={"fields": extra},
            )
        data = UpdateFeeScheduleSerializer(data=request.data)
        data.is_valid(raise_exception=True)
        schedule = services.update_schedule(pk, actor=get_actor(request), **data.validated_data)
        return Response(FeeScheduleSerializer(schedule).data)

    @extend_schema(responses=WAYS)
    @action(detail=False, methods=["get"])
    def ways(self, request):
        """The providers and ways of paying a schedule may be entered for."""
        return Response(services.ways_of_paying())

    @extend_schema(request=EstimateSerializer, responses=ESTIMATE)
    @action(detail=False, methods=["post"])
    def estimate(self, request):
        """Fees on one amount with a typed payment mix, and the price that keeps the amount
        after fees (doc 05 §9). Nothing is saved."""
        data = EstimateSerializer(data=request.data)
        data.is_valid(raise_exception=True)
        return Response(services.estimate(**data.validated_data))


# ---------------------------------------------------------------- pricing assistant (6.7)

COST_VIEW = "catalogue.cost.view"


class PriceLineSerializer(serializers.ModelSerializer):
    class Meta:
        model = PriceRecommendationLine
        fields = [
            "id",
            "variant",
            "product_id",
            "name",
            "old_price",
            "cost",
            "new_price",
            "margin_before",
            "margin_after",
            "status",
            "why",
            "selected",
            "applied_price_version_id",
            "apply_note",
        ]

    def to_representation(self, instance):
        data = super().to_representation(instance)
        if not self.context.get("show_cost"):
            data["cost"] = data["margin_before"] = data["margin_after"] = None
        return data


class PriceRunSerializer(serializers.ModelSerializer):
    ran_by_name = serializers.CharField(source="ran_by.user.display_name", read_only=True)
    decided_by_name = serializers.CharField(
        source="decided_by.user.display_name", read_only=True, allow_null=True, default=None
    )
    counts = serializers.SerializerMethodField()

    class Meta:
        model = PriceRecommendationRun
        fields = [
            "id",
            "number",
            "strategy",
            "change_percent",
            "target_margin_percent",
            "min_margin_percent",
            "max_increase_percent",
            "rounding",
            "mix",
            "mix_source",
            "product_ids",
            "category_ids",
            "excluded_product_ids",
            "all_products",
            "currency",
            "ran_by",
            "ran_by_name",
            "ran_at",
            "status",
            "approval_request_id",
            "asked_at",
            "reason",
            "decided_by_name",
            "decided_at",
            "decision_note",
            "applied_count",
            "counts",
        ]

    def get_counts(self, obj) -> dict:
        found = {s: 0 for s in PriceRecommendationLine.Status.values}
        for status_, n in obj.lines.values_list("status").annotate(n=Count("id")):
            found[status_] = n
        return found


class PriceRunDetailSerializer(PriceRunSerializer):
    lines = serializers.SerializerMethodField()

    class Meta(PriceRunSerializer.Meta):
        fields = [*PriceRunSerializer.Meta.fields, "lines"]

    def get_lines(self, obj) -> list[dict]:
        rows = obj.lines.order_by("status", "name")
        return PriceLineSerializer(rows, many=True, context=self.context).data


class CreatePriceRunSerializer(serializers.Serializer):
    strategy = serializers.ChoiceField(PriceRecommendationRun.Strategy.choices)
    mix = MixPartSerializer(many=True)
    mix_source = serializers.CharField(max_length=200, required=False, allow_blank=True)
    product_ids = serializers.ListField(child=serializers.UUIDField(), required=False)
    category_ids = serializers.ListField(child=serializers.UUIDField(), required=False)
    excluded_product_ids = serializers.ListField(child=serializers.UUIDField(), required=False)
    all_products = serializers.BooleanField(required=False, default=False)
    change_percent = serializers.DecimalField(
        max_digits=7, decimal_places=2, required=False, allow_null=True
    )
    target_margin_percent = serializers.DecimalField(
        max_digits=7, decimal_places=2, required=False, allow_null=True
    )
    min_margin_percent = serializers.DecimalField(
        max_digits=7, decimal_places=2, required=False, allow_null=True
    )
    max_increase_percent = serializers.DecimalField(
        max_digits=7, decimal_places=2, required=False, allow_null=True
    )
    rounding = serializers.DecimalField(max_digits=8, decimal_places=4, required=False)


class AskPriceRunSerializer(serializers.Serializer):
    line_ids = serializers.ListField(child=serializers.UUIDField())
    reason = serializers.CharField(max_length=200)


class DecidePriceRunSerializer(serializers.Serializer):
    reason = serializers.CharField(max_length=200, required=False, allow_blank=True)


class PriceRunViewSet(mixins.ListModelMixin, mixins.RetrieveModelMixin, viewsets.GenericViewSet):
    """The pricing assistant (step 6.7, doc 21 §5.7): runs, their suggestions, asking for
    approval, and approving (which applies them). Planning, not a surcharge: the same price
    for every way of paying."""

    isolation_model = PriceRecommendationRun
    pagination_ordering = "-number"
    required_permissions = {
        "list": assistant.RUN,
        "retrieve": assistant.RUN,
        "create": assistant.RUN,
        "ask": assistant.RUN,
        "withdraw": assistant.RUN,
        "apply": assistant.RUN,
        "approve": assistant.APPROVE,
        "decline": assistant.APPROVE,
    }

    def check_permissions(self, request):
        # Approvers see the runs they are asked to approve, unless the assistant is off.
        if (
            self.action in ("list", "retrieve")
            and check(get_actor(request), assistant.APPROVE)
            and not module_turned_off(assistant.APPROVE)
        ):
            return
        super().check_permissions(request)

    def get_queryset(self):
        if getattr(self, "swagger_fake_view", False):
            return PriceRecommendationRun.all_tenants.none()
        return PriceRecommendationRun.objects.select_related("ran_by__user", "decided_by__user")

    def get_serializer_class(self):
        return PriceRunDetailSerializer if self.action == "retrieve" else PriceRunSerializer

    def get_serializer_context(self):
        return {**super().get_serializer_context(), "show_cost": self._show_cost()}

    def _show_cost(self):
        return check(get_actor(self.request), COST_VIEW)

    def _detail(self, run, code=status.HTTP_200_OK):
        data = PriceRunDetailSerializer(run, context={"show_cost": self._show_cost()}).data
        return Response(data, status=code)

    def retrieve(self, request, pk=None):
        return self._detail(assistant.view(self.get_object()))

    @extend_schema(request=CreatePriceRunSerializer, responses={201: PriceRunDetailSerializer})
    def create(self, request):
        data = CreatePriceRunSerializer(data=request.data)
        data.is_valid(raise_exception=True)
        if not self._show_cost():
            raise PermissionDeniedError("The assistant works from cost prices you cannot see.")
        run = assistant.create_run(actor=get_actor(request), **data.validated_data)
        return self._detail(run, status.HTTP_201_CREATED)

    @extend_schema(request=AskPriceRunSerializer, responses=PriceRunDetailSerializer)
    @action(detail=True, methods=["post"])
    def ask(self, request, pk=None):
        """Ask for approval of the chosen changes, as one request."""
        run = self.get_object()
        data = AskPriceRunSerializer(data=request.data)
        data.is_valid(raise_exception=True)
        run = assistant.ask_to_apply(
            run.pk,
            actor=get_actor(request),
            device=getattr(request.auth, "device", None),
            **data.validated_data,
        )
        return self._detail(run)

    @extend_schema(request=DecidePriceRunSerializer, responses=PriceRunDetailSerializer)
    @action(detail=True, methods=["post"])
    def approve(self, request, pk=None):
        """Approve the prices and apply them now (never one's own run)."""
        run = self.get_object()
        data = DecidePriceRunSerializer(data=request.data)
        data.is_valid(raise_exception=True)
        run = assistant.approve_run(
            run.pk,
            approver=get_actor(request),
            device=getattr(request.auth, "device", None),
            reason=data.validated_data.get("reason", ""),
        )
        return self._detail(run)

    @extend_schema(request=DecidePriceRunSerializer, responses=PriceRunDetailSerializer)
    @action(detail=True, methods=["post"])
    def decline(self, request, pk=None):
        run = self.get_object()
        data = DecidePriceRunSerializer(data=request.data)
        data.is_valid(raise_exception=True)
        run = assistant.decline_run(
            run.pk,
            approver=get_actor(request),
            device=getattr(request.auth, "device", None),
            reason=data.validated_data.get("reason", ""),
        )
        return self._detail(run)

    @extend_schema(request=None, responses=PriceRunDetailSerializer)
    @action(detail=True, methods=["post"])
    def apply(self, request, pk=None):
        """Apply a run approved on the approvals screen."""
        run = assistant.apply_run(self.get_object().pk, actor=get_actor(request))
        return self._detail(run)

    @extend_schema(request=None, responses=PriceRunDetailSerializer)
    @action(detail=True, methods=["post"])
    def withdraw(self, request, pk=None):
        """Take the request back to choose again."""
        run = assistant.withdraw_run(self.get_object().pk, actor=get_actor(request))
        return self._detail(run)
