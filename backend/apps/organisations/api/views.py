from rest_framework import mixins, serializers, viewsets
from rest_framework.exceptions import PermissionDenied
from rest_framework.response import Response
from rest_framework.views import APIView

from apps.platform_core.fields import ScopedPrimaryKeyRelatedField
from apps.platform_core.policy import check, get_actor, scope_branch_ids

from .. import services
from ..models import Branch, Organisation, Outlet, Register


class OrganisationSerializer(serializers.ModelSerializer):
    shifts_on = serializers.SerializerMethodField(
        help_text="Whether tills use shifts now: `use_shifts`, or the plan's default when null."
    )

    class Meta:
        model = Organisation
        fields = [
            "id",
            "legal_name",
            "trading_name",
            "tin",
            "vat_registered",
            "phone",
            "receipt_footer",
            "use_shifts",
            "shifts_on",
            "currency",
            "locale",
            "timezone",
            "rounding_rule",
            "created_at",
            "updated_at",
        ]
        read_only_fields = ["id", "created_at", "updated_at"]

    def get_shifts_on(self, org) -> bool:
        return services.shifts_on(org)


class OrganisationView(APIView):
    """The business's primary organisation (one per tenant in the MVP)."""

    serializer_class = OrganisationSerializer
    required_permissions = {
        "GET": "organisations.organisation.view",
        "PATCH": "organisations.organisation.edit",
    }

    def get(self, request):
        return Response(OrganisationSerializer(services.primary_organisation()).data)

    def patch(self, request):
        org = services.primary_organisation()
        serializer = OrganisationSerializer(org, data=request.data, partial=True)
        serializer.is_valid(raise_exception=True)
        services.update_organisation(org, actor=get_actor(request), **serializer.validated_data)
        return Response(OrganisationSerializer(org).data)


class BranchSerializer(serializers.ModelSerializer):
    class Meta:
        model = Branch
        fields = ["id", "code", "name", "address", "timezone", "is_active", "created_at"]
        read_only_fields = ["id", "created_at"]
        validators = []  # uniqueness is enforced by the service with a clear error code


class ScopedViewSet(viewsets.GenericViewSet):
    """Base for branch-scoped resources: list/detail querysets are limited to the branches
    the actor may view, so out-of-scope records return 404."""

    isolation_model = None
    view_permission = None

    def get_queryset(self):
        if getattr(self, "swagger_fake_view", False):
            return self.isolation_model.all_tenants.none()
        qs = self.isolation_model.objects.all()
        branches = scope_branch_ids(get_actor(self.request), self.view_permission)
        if branches is not None:
            qs = qs.filter(**{self.branch_lookup: branches})
        return qs


class BranchViewSet(
    mixins.ListModelMixin,
    mixins.RetrieveModelMixin,
    mixins.CreateModelMixin,
    mixins.UpdateModelMixin,
    ScopedViewSet,
):
    serializer_class = BranchSerializer
    isolation_model = Branch
    view_permission = "organisations.branch.view"
    branch_lookup = "id__in"
    http_method_names = ["get", "post", "patch", "head", "options"]
    pagination_ordering = "code"
    required_permissions = {
        "list": "organisations.branch.view",
        "retrieve": "organisations.branch.view",
        "create": "organisations.branch.create",
        "partial_update": "organisations.branch.edit",
    }

    def perform_create(self, serializer):
        serializer.instance = services.create_branch(
            actor=get_actor(self.request),
            organisation=services.primary_organisation(),
            **serializer.validated_data,
        )

    def perform_update(self, serializer):
        services.update_branch(
            serializer.instance, actor=get_actor(self.request), **serializer.validated_data
        )


class RegisterSerializer(serializers.ModelSerializer):
    branch = ScopedPrimaryKeyRelatedField(Branch)
    outlet = ScopedPrimaryKeyRelatedField(Outlet, required=False, allow_null=True)

    class Meta:
        model = Register
        fields = [
            "id",
            "branch",
            "outlet",
            "code",
            "name",
            "is_active",
            "receipt_paper",
            "created_at",
        ]
        read_only_fields = ["id", "created_at"]
        validators = []

    def validate(self, attrs):
        outlet = attrs.get("outlet")
        branch = attrs.get("branch") or getattr(self.instance, "branch", None)
        if outlet and branch and outlet.branch_id != branch.id:
            raise serializers.ValidationError({"outlet": "Outlet belongs to another branch."})
        return attrs


class RegisterViewSet(
    mixins.ListModelMixin,
    mixins.RetrieveModelMixin,
    mixins.CreateModelMixin,
    mixins.UpdateModelMixin,
    ScopedViewSet,
):
    serializer_class = RegisterSerializer
    isolation_model = Register
    view_permission = "organisations.register.view"
    branch_lookup = "branch_id__in"
    http_method_names = ["get", "post", "patch", "head", "options"]
    pagination_ordering = "code"
    required_permissions = {
        "list": "organisations.register.view",
        "retrieve": "organisations.register.view",
        "create": "organisations.register.create",
        "partial_update": "organisations.register.edit",
    }

    def get_queryset(self):
        qs = super().get_queryset()
        if self.request.query_params.get("branch"):
            qs = qs.filter(branch_id=self.request.query_params["branch"])
        return qs

    def _require_branch_scope(self, permission, branch):
        if not check(get_actor(self.request), permission, branch_id=branch.id):
            raise PermissionDenied("You cannot manage registers in this branch.")

    def perform_create(self, serializer):
        data = serializer.validated_data
        self._require_branch_scope("organisations.register.create", data["branch"])
        serializer.instance = services.create_register(actor=get_actor(self.request), **data)

    def perform_update(self, serializer):
        if "branch" in serializer.validated_data:
            self._require_branch_scope(
                "organisations.register.edit", serializer.validated_data["branch"]
            )
        services.update_register(
            serializer.instance, actor=get_actor(self.request), **serializer.validated_data
        )
