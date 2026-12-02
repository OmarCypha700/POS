from drf_spectacular.utils import extend_schema
from rest_framework import mixins, serializers, status, viewsets
from rest_framework.decorators import action
from rest_framework.generics import get_object_or_404
from rest_framework.response import Response

from apps.accounts.models import Membership
from apps.organisations import services as org_services
from apps.platform_core.fields import ScopedPrimaryKeyRelatedField
from apps.platform_core.policy import get_actor

from .. import services
from ..evaluator import evaluator
from ..models import Permission, Role, ScopeAssignment

# ---------------------------------------------------------------- permissions


class PermissionSerializer(serializers.ModelSerializer):
    class Meta:
        model = Permission
        fields = ["code", "module", "description"]


class PermissionViewSet(mixins.ListModelMixin, viewsets.GenericViewSet):
    serializer_class = PermissionSerializer
    pagination_class = None
    queryset = Permission.objects.order_by("code")  # platform catalogue, not tenant data
    required_permissions = {"list": "access_control.permission.view"}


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
        data["permissions"] = sorted(
            instance.role_permissions.values_list("permission_id", flat=True)
        )
        return data


class RoleViewSet(
    mixins.ListModelMixin,
    mixins.RetrieveModelMixin,
    mixins.CreateModelMixin,
    mixins.UpdateModelMixin,
    viewsets.GenericViewSet,
):
    serializer_class = RoleSerializer
    pagination_class = None
    isolation_model = Role
    http_method_names = ["get", "post", "patch", "head", "options"]
    required_permissions = {
        "list": "access_control.role.view",
        "retrieve": "access_control.role.view",
        "create": "access_control.role.create",
        "partial_update": "access_control.role.edit",
    }

    def get_queryset(self):
        if getattr(self, "swagger_fake_view", False):
            return Role.all_tenants.none()
        return Role.objects.order_by("name")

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

    class Meta:
        model = Membership
        fields = ["id", "user", "status", "assignments", "created_at"]
        read_only_fields = fields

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
