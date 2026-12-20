from drf_spectacular.utils import extend_schema
from rest_framework import mixins, serializers, viewsets
from rest_framework.exceptions import PermissionDenied
from rest_framework.response import Response
from rest_framework.views import APIView

from apps.platform_core.fields import ScopedPrimaryKeyRelatedField
from apps.platform_core.policy import AUTHENTICATED, check, get_actor, scope_branch_ids

from .. import display, modules, services
from ..models import Branch, DisplaySlide, Organisation, Outlet, Register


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
            "business_type",
            "tin",
            "vat_registered",
            "phone",
            "receipt_footer",
            "use_shifts",
            "shifts_on",
            "require_shift_for_cash",
            "expiring_soon_days",
            "currency",
            "locale",
            "timezone",
            "rounding_rule",
            "created_at",
            "updated_at",
        ]
        read_only_fields = ["id", "created_at", "updated_at"]
        extra_kwargs = {"expiring_soon_days": {"min_value": 1, "max_value": 730}}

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


class DisplaySlideSerializer(serializers.ModelSerializer):
    class Meta:
        model = DisplaySlide
        fields = [
            "id",
            "kind",
            "headline",
            "body",
            "image",
            "starts_on",
            "ends_on",
            "position",
            "is_active",
        ]
        read_only_fields = ["id"]
        extra_kwargs = {
            "kind": {"required": False},
            "headline": {"required": False},
            "body": {"required": False},
            "image": {"required": False},
            "position": {"required": False},
        }

    def validate(self, attrs):
        return attrs  # checked, with clear messages, by the service (display.clean_slide)


class DisplayLogoSerializer(serializers.Serializer):
    logo = serializers.CharField(
        allow_blank=True, help_text="An image data address, or empty to remove the logo."
    )


class TillDisplaySerializer(serializers.Serializer):
    version = serializers.CharField()
    name = serializers.CharField(allow_blank=True)
    logo = serializers.CharField(allow_blank=True)
    slides = DisplaySlideSerializer(many=True)


class TillDisplayView(APIView):
    """What a till draws on the customer screen and receipts (doc 29): the name, the logo and
    the promotions that are switched on. Any signed-in member's till may read it."""

    serializer_class = TillDisplaySerializer
    required_permissions = {"GET": AUTHENTICATED}

    @extend_schema(responses=TillDisplaySerializer)
    def get(self, request):
        profile = display.till_profile()
        return Response({"version": display.profile_version(profile), **profile})


class DisplayAdminView(APIView):
    """The owner's side: the logo (the promotions are `display-slides`)."""

    serializer_class = DisplayLogoSerializer
    required_permissions = {
        "GET": "organisations.display.manage",
        "PATCH": "organisations.display.manage",
    }

    @extend_schema(responses=DisplayLogoSerializer)
    def get(self, request):
        return Response({"logo": services.primary_organisation().display_logo})

    @extend_schema(request=DisplayLogoSerializer, responses=DisplayLogoSerializer)
    def patch(self, request):
        data = DisplayLogoSerializer(data=request.data)
        data.is_valid(raise_exception=True)
        org = display.set_logo(actor=get_actor(request), logo=data.validated_data["logo"])
        return Response({"logo": org.display_logo})


class DisplaySlideViewSet(
    mixins.ListModelMixin,
    mixins.CreateModelMixin,
    mixins.UpdateModelMixin,
    mixins.DestroyModelMixin,
    viewsets.GenericViewSet,
):
    """Promotions on the customer screen's idle screen: a picture, or a headline and text."""

    serializer_class = DisplaySlideSerializer
    isolation_model = DisplaySlide
    pagination_ordering = ("position", "created_at")  # the order they are shown in
    http_method_names = ["get", "post", "patch", "delete", "head", "options"]
    required_permissions = {
        "list": "organisations.display.manage",
        "create": "organisations.display.manage",
        "partial_update": "organisations.display.manage",
        "destroy": "organisations.display.manage",
    }

    def get_queryset(self):
        if getattr(self, "swagger_fake_view", False):
            return DisplaySlide.all_tenants.none()
        return DisplaySlide.objects.order_by("position", "created_at")

    def create(self, request, *args, **kwargs):
        data = self.get_serializer(data=request.data)
        data.is_valid(raise_exception=True)
        slide = display.create_slide(actor=get_actor(request), **data.validated_data)
        return Response(DisplaySlideSerializer(slide).data, status=201)

    def partial_update(self, request, *args, **kwargs):
        slide = self.get_object()
        data = self.get_serializer(slide, data=request.data, partial=True)
        data.is_valid(raise_exception=True)
        slide = display.update_slide(slide, actor=get_actor(request), **data.validated_data)
        return Response(DisplaySlideSerializer(slide).data)

    def destroy(self, request, *args, **kwargs):
        display.delete_slide(self.get_object(), actor=get_actor(request))
        return Response(status=204)


class FeatureSerializer(serializers.Serializer):
    key = serializers.CharField()
    name = serializers.CharField()
    description = serializers.CharField()
    on = serializers.BooleanField(help_text="In force now.")
    allowed = serializers.BooleanField(help_text="The plan or licence includes it.")
    choice = serializers.BooleanField(allow_null=True, help_text="The owner's; null = default.")
    default_on = serializers.BooleanField()
    plan_needed = serializers.CharField(allow_null=True)
    turn_on_first = serializers.ListField(child=serializers.CharField())
    blockers = serializers.ListField(
        child=serializers.CharField(), help_text="Why it cannot be turned off now."
    )


class FeatureChangesSerializer(serializers.Serializer):
    changes = serializers.DictField(help_text="{module key: true, false or null (default)}")


class FeaturesView(APIView):
    """The modules of the business (doc 27): which are on, and turning them on and off."""

    serializer_class = FeatureSerializer
    required_permissions = {
        "GET": "organisations.organisation.edit",
        "PATCH": "organisations.organisation.edit",
    }

    @extend_schema(responses=FeatureSerializer(many=True))
    def get(self, request):
        return Response(modules.describe())

    @extend_schema(request=FeatureChangesSerializer, responses=FeatureSerializer(many=True))
    def patch(self, request):
        data = FeatureChangesSerializer(data=request.data)
        data.is_valid(raise_exception=True)
        organisation = services.primary_organisation()
        modules.set_switches(organisation, data.validated_data["changes"], actor=get_actor(request))
        return Response(modules.describe())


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
