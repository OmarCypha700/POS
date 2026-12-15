from django.contrib.auth.password_validation import validate_password
from django.db.models import Count
from django.utils import timezone
from drf_spectacular.utils import extend_schema
from rest_framework import mixins, serializers, status, viewsets
from rest_framework.decorators import action
from rest_framework.generics import get_object_or_404
from rest_framework.response import Response
from rest_framework.views import APIView

from apps.accounts import two_step as account_two_step
from apps.accounts.models import Membership
from apps.organisations import modules
from apps.organisations import services as org_services
from apps.platform_core.fields import ScopedPrimaryKeyRelatedField
from apps.platform_core.policy import effective_permissions, get_actor

from .. import services
from ..evaluator import evaluator
from ..models import Permission, Role, ScopeAssignment
from ..templates import DISCOUNT_GIVE, DISCOUNT_LIMIT

# ---------------------------------------------------------------- permissions


class PermissionSerializer(serializers.ModelSerializer):
    switched_off = serializers.SerializerMethodField(
        help_text="The module this belongs to, if the business has turned it off (doc 27)."
    )
    held_while_off = serializers.SerializerMethodField(
        help_text="Switched off, but yours when it is on, so you may still give it to a role."
    )

    class Meta:
        model = Permission
        fields = ["code", "module", "description", "switched_off", "held_while_off"]

    def get_switched_off(self, permission) -> str | None:
        return self.context.get("switched_off", {}).get(permission.code)

    def get_held_while_off(self, permission) -> bool:
        off = permission.code in self.context.get("switched_off", {})
        return off and permission.code in self.context.get("held", set())


class PermissionViewSet(mixins.ListModelMixin, viewsets.GenericViewSet):
    serializer_class = PermissionSerializer
    pagination_class = None
    queryset = Permission.objects.order_by("code")  # platform catalogue, not tenant data
    required_permissions = {"list": "access_control.permission.view"}

    def get_serializer_context(self):
        context = super().get_serializer_context()
        if getattr(self, "swagger_fake_view", False):
            return context
        context["switched_off"] = {
            code: state.module.name
            for state in modules.states().values()
            if state.turned_off
            for code in state.module.permissions
        }
        context["held"] = effective_permissions(get_actor(self.request))
        return context


# ---------------------------------------------------------------- roles


class RoleSerializer(serializers.ModelSerializer):
    # Write-only here; the read value comes from role_permissions in to_representation.
    permissions = serializers.ListField(
        child=serializers.CharField(), required=False, write_only=True
    )

    class Meta:
        model = Role
        fields = [
            "id",
            "name",
            "description",
            "template_code",
            "is_system",
            "grants_all",
            "permissions",
            "created_at",
        ]
        read_only_fields = ["id", "template_code", "is_system", "grants_all", "created_at"]
        validators = []

    def to_representation(self, instance):
        data = super().to_representation(instance)
        held = {rp.permission_id: rp.conditions for rp in instance.role_permissions.all()}
        data["permissions"] = sorted(held)
        data["is_template"] = bool(instance.template_code)
        data["people"] = self.context.get("people", {}).get(instance.id, 0)
        # Discounts (step 4.3): whether the role may give them, and its limit (null = none).
        gives = instance.grants_all or DISCOUNT_GIVE in held
        data["gives_discount"] = gives
        data["discount_limit"] = (
            held[DISCOUNT_GIVE].get(DISCOUNT_LIMIT) if gives and not instance.grants_all else None
        )
        # Permissions added to the system since this custom role was made or last edited.
        offered = set(instance.template_permissions_offered or [])
        catalogue = self.context.get("catalogue")
        data["new_permissions"] = (
            sorted(catalogue - offered)
            if catalogue is not None and offered and not instance.template_code
            else []
        )
        return data


class RoleCopySerializer(serializers.Serializer):
    name = serializers.CharField(max_length=100)
    description = serializers.CharField(max_length=300, required=False, allow_blank=True)


class RoleViewSet(
    mixins.ListModelMixin,
    mixins.RetrieveModelMixin,
    mixins.CreateModelMixin,
    mixins.UpdateModelMixin,
    mixins.DestroyModelMixin,
    viewsets.GenericViewSet,
):
    """Roles (doc 19 §5.3). Built-in roles are read-only: copy one to make your own. A custom
    role can be deleted only when nobody has it."""

    serializer_class = RoleSerializer
    pagination_class = None
    isolation_model = Role
    http_method_names = ["get", "post", "patch", "delete", "head", "options"]
    required_permissions = {
        "list": "access_control.role.view",
        "retrieve": "access_control.role.view",
        "create": "access_control.role.create",
        "copy": "access_control.role.create",
        "partial_update": "access_control.role.edit",
        "destroy": "access_control.role.edit",
    }

    def get_queryset(self):
        if getattr(self, "swagger_fake_view", False):
            return Role.all_tenants.none()
        return Role.objects.prefetch_related("role_permissions").order_by("name")

    def get_serializer_context(self):
        context = super().get_serializer_context()
        if getattr(self, "swagger_fake_view", False):
            return context
        rows = (
            ScopeAssignment.objects.filter(membership__status=Membership.Status.ACTIVE)
            .values("role_id")
            .annotate(n=Count("membership_id", distinct=True))
        )
        context["people"] = {r["role_id"]: r["n"] for r in rows}
        context["catalogue"] = set(Permission.objects.values_list("code", flat=True))
        return context

    @extend_schema(request=RoleCopySerializer, responses={201: RoleSerializer})
    @action(detail=True, methods=["post"])
    def copy(self, request, pk=None):
        source = self.get_object()  # another business's id is "not found", before validation
        data = RoleCopySerializer(data=request.data)
        data.is_valid(raise_exception=True)
        role = services.copy_role(source, actor=get_actor(request), **data.validated_data)
        role = self.get_queryset().get(pk=role.pk)
        return Response(self.get_serializer(role).data, status=status.HTTP_201_CREATED)

    def perform_destroy(self, instance):
        services.delete_role(instance, actor=get_actor(self.request))

    def perform_create(self, serializer):
        serializer.instance = services.create_role(
            actor=get_actor(self.request), **serializer.validated_data
        )

    def perform_update(self, serializer):
        services.update_role(
            serializer.instance, actor=get_actor(self.request), **serializer.validated_data
        )


# ---------------------------------------------------------------- members


class AssignmentSerializer(serializers.ModelSerializer):
    role = ScopedPrimaryKeyRelatedField(Role)
    role_name = serializers.CharField(source="role.name", read_only=True)
    scope_ids = serializers.ListField(child=serializers.UUIDField(), required=False)

    class Meta:
        model = ScopeAssignment
        fields = ["id", "role", "role_name", "scope_type", "scope_ids"]
        read_only_fields = ["id"]
        validators = []


class MemberSerializer(serializers.ModelSerializer):
    user = serializers.SerializerMethodField()
    assignments = AssignmentSerializer(many=True, read_only=True)
    two_step = serializers.SerializerMethodField(help_text="Two-step sign-in is on (step 5.5)")
    paused_until = serializers.SerializerMethodField(
        help_text="Step 5.6: signing in is paused until then, after too many wrong passwords"
    )

    class Meta:
        model = Membership
        fields = ["id", "user", "status", "assignments", "two_step", "paused_until", "created_at"]
        read_only_fields = fields

    def get_paused_until(self, obj) -> str | None:
        until = obj.user.paused_until
        return until.isoformat() if until and until > timezone.now() else None

    def get_two_step(self, obj) -> bool:
        # One query for a whole list: the ids are worked out once and kept in the context.
        cache = self.context.setdefault("_two_step_ids", {})
        if "ids" not in cache:
            parent = getattr(self, "parent", None)
            members = getattr(parent, "instance", None) if parent is not None else None
            user_ids = [m.user_id for m in members] if members is not None else [obj.user_id]
            cache["ids"] = account_two_step.enabled_user_ids(user_ids)
        if str(obj.user_id) not in cache["ids"]:
            cache["ids"] |= account_two_step.enabled_user_ids([obj.user_id])
        return str(obj.user_id) in cache["ids"]

    def get_user(self, obj) -> dict:
        return {
            "id": str(obj.user_id),
            "display_name": obj.user.display_name,
            "email": obj.user.email,
            "phone": obj.user.phone,
        }


class MemberCreateSerializer(serializers.Serializer):
    display_name = serializers.CharField(max_length=150)
    email = serializers.EmailField(required=False, allow_null=True)
    phone = serializers.CharField(max_length=20, required=False, allow_null=True)
    password = serializers.CharField(
        required=False, allow_null=True, write_only=True, trim_whitespace=False, min_length=10
    )
    role = ScopedPrimaryKeyRelatedField(Role)
    scope_type = serializers.ChoiceField(choices=ScopeAssignment.ScopeType.choices)
    scope_ids = serializers.ListField(child=serializers.UUIDField(), required=False)

    def validate_password(self, value):
        if value:
            validate_password(value)
        return value


class MemberPasswordSerializer(serializers.Serializer):
    password = serializers.CharField(write_only=True, trim_whitespace=False)

    def validate_password(self, value):
        validate_password(value)
        return value


class MemberStatusSerializer(serializers.Serializer):
    status = serializers.ChoiceField(choices=Membership.Status.choices)


class MemberViewSet(mixins.ListModelMixin, mixins.RetrieveModelMixin, viewsets.GenericViewSet):
    serializer_class = MemberSerializer
    isolation_model = Membership
    pagination_class = None
    required_permissions = {
        "list": "access_control.member.view",
        "retrieve": "access_control.member.view",
        "create": "access_control.member.create",
        "partial_update": "access_control.member.edit",
        "assignments": "access_control.member.edit",
        "remove_assignment": "access_control.member.edit",
        "password": "access_control.member.edit",
        "unpause": "access_control.member.unpause",
        # Step 5.5, paused: only while two-step sign-in is switched on.
        **(
            {"two_step_reset": "access_control.member.two_step_reset"}
            if account_two_step.ENABLED
            else {}
        ),
    }

    def get_queryset(self):
        if getattr(self, "swagger_fake_view", False):
            return Membership.all_tenants.none()
        qs = (
            Membership.objects.select_related("user")
            .prefetch_related("assignments__role")
            .order_by("created_at")
        )
        branches = evaluator.scope_branch_ids(get_actor(self.request), "access_control.member.view")
        if branches is None:
            return qs
        # Branch-scoped viewers see members assigned within their branches.
        return [m for m in qs if self._within(m, branches)]

    @staticmethod
    def _within(membership, branches):
        branch_strs = {str(b) for b in branches}
        for a in membership.assignments.all():
            if a.scope_type == ScopeAssignment.ScopeType.BRANCH and branch_strs & set(a.scope_ids):
                return True
            if a.scope_type == ScopeAssignment.ScopeType.REGISTER:
                from apps.organisations.selectors import branch_ids_for_registers

                if branch_strs & {str(b) for b in branch_ids_for_registers(a.scope_ids)}:
                    return True
        return False

    def get_object(self):
        queryset = self.get_queryset()
        if isinstance(queryset, list):
            matches = [m for m in queryset if str(m.pk) == str(self.kwargs["pk"])]
            if not matches:
                from django.http import Http404

                raise Http404
            obj = matches[0]
        else:
            obj = get_object_or_404(queryset, pk=self.kwargs["pk"])
        self.check_object_permissions(self.request, obj)
        return obj

    @extend_schema(request=MemberCreateSerializer, responses={201: MemberSerializer})
    def create(self, request):
        data = MemberCreateSerializer(data=request.data)
        data.is_valid(raise_exception=True)
        membership = services.add_member(
            actor=get_actor(request),
            organisation=org_services.primary_organisation(),
            **data.validated_data,
        )
        return Response(MemberSerializer(membership).data, status=status.HTTP_201_CREATED)

    @extend_schema(request=MemberStatusSerializer, responses=MemberSerializer)
    def partial_update(self, request, pk=None):
        membership = self.get_object()
        data = MemberStatusSerializer(data=request.data)
        data.is_valid(raise_exception=True)
        services.set_member_status(
            actor=get_actor(request), membership=membership, status=data.validated_data["status"]
        )
        return Response(MemberSerializer(membership).data)

    @extend_schema(request=MemberPasswordSerializer, responses={204: None})
    @action(detail=True, methods=["post"])
    def password(self, request, pk=None):
        """Give a staff member a new password; they are signed out on every device."""
        membership = self.get_object()
        data = MemberPasswordSerializer(data=request.data)
        data.is_valid(raise_exception=True)
        services.set_member_password(
            actor=get_actor(request),
            membership=membership,
            password=data.validated_data["password"],
        )
        return Response(status=status.HTTP_204_NO_CONTENT)

    if account_two_step.ENABLED:  # step 5.5, paused: the action exists only when it is on

        @extend_schema(request=None, responses={204: None})
        @action(detail=True, methods=["post"], url_path="two-step-reset")
        def two_step_reset(self, request, pk=None):
            """Turn off a staff member's two-step sign-in (a lost phone); they set it up
            again at their next sign-in if the business requires it, or from their profile."""
            services.reset_member_two_step(actor=get_actor(request), membership=self.get_object())
            return Response(status=status.HTTP_204_NO_CONTENT)

    @extend_schema(request=None, responses={204: None})
    @action(detail=True, methods=["post"])
    def unpause(self, request, pk=None):
        """Let someone sign in again now, after the pause for too many wrong passwords."""
        services.lift_member_pause(actor=get_actor(request), membership=self.get_object())
        return Response(status=status.HTTP_204_NO_CONTENT)

    @extend_schema(request=AssignmentSerializer, responses={201: AssignmentSerializer})
    @action(detail=True, methods=["post"])
    def assignments(self, request, pk=None):
        membership = self.get_object()
        data = AssignmentSerializer(data=request.data)
        data.is_valid(raise_exception=True)
        assignment = services.assign_role(
            actor=get_actor(request), membership=membership, **data.validated_data
        )
        return Response(AssignmentSerializer(assignment).data, status=status.HTTP_201_CREATED)

    @extend_schema(request=None, responses={204: None})
    @action(
        detail=True,
        methods=["delete"],
        url_path=r"assignments/(?P<assignment_id>[0-9a-f-]{36})",
    )
    def remove_assignment(self, request, pk=None, assignment_id=None):
        membership = self.get_object()
        assignment = get_object_or_404(
            ScopeAssignment.objects.select_related("role", "membership"),
            pk=assignment_id,
            membership=membership,
        )
        services.remove_assignment(actor=get_actor(request), assignment=assignment)
        return Response(status=status.HTTP_204_NO_CONTENT)


# ---------------------------------------------------------------- two-step requirement


class TwoStepRequirementSerializer(serializers.Serializer):
    permissions = serializers.ListField(
        child=serializers.CharField(),
        allow_empty=True,
        help_text="Anyone holding one of these must use two-step sign-in; empty = nobody",
    )


class TwoStepMemberSerializer(serializers.Serializer):
    membership_id = serializers.UUIDField()
    display_name = serializers.CharField()
    set_up = serializers.BooleanField()


class TwoStepRequirementResultSerializer(TwoStepRequirementSerializer):
    suggested = serializers.ListField(child=serializers.CharField())
    members = TwoStepMemberSerializer(many=True, help_text="Active staff who must use it")


class TwoStepRequirementView(APIView):
    """Who must use two-step sign-in (step 5.5, D-P7): off by default; the owner chooses the
    permissions that make someone need it. People already signed in (tills) stay signed in;
    it applies at their next sign-in."""

    required_permissions = {
        "GET": "access_control.two_step.require",
        "PUT": "access_control.two_step.require",
    }

    def _body(self):
        codes = services.two_step_requirement()
        wanted = set(codes)
        members = []
        if wanted:
            active = (
                Membership.objects.select_related("user")
                .filter(status=Membership.Status.ACTIVE)
                .order_by("created_at")
            )
            active = [m for m in active if wanted & effective_permissions(m)]
            on = account_two_step.enabled_user_ids([m.user_id for m in active])
            members = [
                {
                    "membership_id": str(m.id),
                    "display_name": m.user.display_name,
                    "set_up": str(m.user_id) in on,
                }
                for m in active
            ]
        return {
            "permissions": codes,
            "suggested": account_two_step.DEFAULT_REQUIRED_FOR,
            "members": members,
        }

    @extend_schema(responses=TwoStepRequirementResultSerializer)
    def get(self, request):
        return Response(self._body())

    @extend_schema(
        request=TwoStepRequirementSerializer, responses=TwoStepRequirementResultSerializer
    )
    def put(self, request):
        data = TwoStepRequirementSerializer(data=request.data)
        data.is_valid(raise_exception=True)
        services.set_two_step_requirement(
            actor=get_actor(request),
            organisation=org_services.primary_organisation(),
            permissions=data.validated_data["permissions"],
        )
        return Response(self._body())
