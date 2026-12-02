from django.db.models import Q
from drf_spectacular.utils import OpenApiParameter, extend_schema
from rest_framework import mixins, serializers, viewsets
from rest_framework.decorators import action
from rest_framework.response import Response

from apps.platform_core.policy import get_actor

from .. import services
from ..models import Customer, CustomerLedgerEntry

MONEY = {"max_digits": 18, "decimal_places": 4}
STATEMENT_LIMIT = 200


class CustomerSerializer(serializers.ModelSerializer):
    class Meta:
        model = Customer
        fields = [
            "id",
            "name",
            "phone",
            "credit_limit",
            "is_active",
            "balance",
            "details_version",
            "server_version",
            "created_at",
            "updated_at",
        ]
        read_only_fields = fields


class CustomerUpdateSerializer(serializers.Serializer):
    details_version = serializers.IntegerField(min_value=1)
    name = serializers.CharField(max_length=120, required=False)
    phone = serializers.CharField(max_length=30, required=False, allow_null=True, allow_blank=True)
    credit_limit = serializers.DecimalField(required=False, allow_null=True, **MONEY)
    is_active = serializers.BooleanField(required=False)


class LedgerEntrySerializer(serializers.ModelSerializer):
    class Meta:
        model = CustomerLedgerEntry
        fields = [
            "id",
            "seq",
            "kind",
            "amount",
            "balance_after",
            "currency",
            "sale_id",
            "payment_id",
            "receipt_no",
            "method",
            "reference",
            "verification",
            "branch",
            "register",
            "membership",
            "occurred_at",
            "recorded_at",
        ]
        read_only_fields = fields


class StatementSerializer(serializers.Serializer):
    customer = CustomerSerializer()
    entries = LedgerEntrySerializer(many=True)
    entry_count = serializers.IntegerField()


class CustomerViewSet(
    mixins.ListModelMixin,
    mixins.RetrieveModelMixin,
    mixins.UpdateModelMixin,
    viewsets.GenericViewSet,
):
    """Customers and what they owe (step 3.3). Customers are created and payments recorded
    through sync push, so they work offline; details are edited here, online."""

    serializer_class = CustomerSerializer
    isolation_model = Customer
    pagination_ordering = "name"
    http_method_names = ["get", "patch", "head", "options"]
    required_permissions = {
        "list": "customers.customer.view",
        "retrieve": "customers.customer.view",
        "partial_update": "customers.customer.edit",
        "statement": "customers.customer.view",
    }

    def get_queryset(self):
        if getattr(self, "swagger_fake_view", False):
            return Customer.all_tenants.none()
        qs = Customer.objects.all()
        params = self.request.query_params
        if params.get("search"):
            term = params["search"].strip()
            digits = "".join(ch for ch in term if ch.isdigit())
            match = Q(name__icontains=term)
            if len(digits) >= 3:
                match |= Q(phone__contains=digits)
            qs = qs.filter(match)
        if params.get("owing") == "true":
            qs = qs.filter(balance__gt=0)
        if params.get("active") in ("true", "false"):
            qs = qs.filter(is_active=params["active"] == "true")
        return qs

    @extend_schema(
        parameters=[
            OpenApiParameter("search", str, description="Name contains, or phone digits"),
            OpenApiParameter("owing", bool, description="Only customers who owe something"),
            OpenApiParameter("active", bool),
        ]
    )
    def list(self, request, *args, **kwargs):
        return super().list(request, *args, **kwargs)

    @extend_schema(request=CustomerUpdateSerializer, responses=CustomerSerializer)
    def partial_update(self, request, pk=None):
        customer = self.get_object()
        data = CustomerUpdateSerializer(data=request.data)
        data.is_valid(raise_exception=True)
        values = dict(data.validated_data)
        customer = services.update_customer(customer, actor=get_actor(request), **values)
        return Response(CustomerSerializer(customer).data)

    @extend_schema(responses=StatementSerializer)
    @action(detail=True, methods=["get"])
    def statement(self, request, pk=None):
        """The customer's most recent ledger entries, newest first (up to 200)."""
        customer = self.get_object()
        entries = CustomerLedgerEntry.objects.filter(customer=customer).order_by("-seq")
        return Response(
            {
                "customer": CustomerSerializer(customer).data,
                "entries": LedgerEntrySerializer(entries[:STATEMENT_LIMIT], many=True).data,
                "entry_count": entries.count(),
            }
        )
