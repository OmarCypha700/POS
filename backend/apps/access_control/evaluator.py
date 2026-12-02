"""Policy evaluation: deny by default; a permission applies only within its scope.

Registered with platform_core.policy at start-up so lower modules can call it.
"""

from dataclasses import dataclass, field
from uuid import UUID

from apps.organisations import selectors as org_selectors

from .models import Permission, RolePermission, ScopeAssignment


@dataclass
class Grant:
    permissions: set
    grants_all: bool
    scope_type: str
    branch_ids: set = field(default_factory=set)
    register_ids: set = field(default_factory=set)

    def has(self, code):
        return self.grants_all or code in self.permissions


def _uuid_set(values):
    out = set()
    for value in values or []:
        try:
            out.add(value if isinstance(value, UUID) else UUID(str(value)))
        except ValueError:
            continue
    return out


def _as_uuid(value):
    if value is None or isinstance(value, UUID):
        return value
    return UUID(str(value))


class Evaluator:
    _cache_attr = "_access_control_grants"

    def grants(self, membership):
        cached = getattr(membership, self._cache_attr, None)
        if cached is not None:
            return cached
        if not membership.is_active:
            grants = []
        else:
            assignments = list(
                ScopeAssignment.objects.filter(membership=membership).select_related("role")
            )
            role_ids = {a.role_id for a in assignments}
            perms_by_role = {}
            for role_id, code in RolePermission.objects.filter(role_id__in=role_ids).values_list(
                "role_id", "permission_id"
            ):
                perms_by_role.setdefault(role_id, set()).add(code)
            grants = []
            for a in assignments:
                grant = Grant(
                    permissions=perms_by_role.get(a.role_id, set()),
                    grants_all=a.role.grants_all,
                    scope_type=a.scope_type,
                )
                ids = _uuid_set(a.scope_ids)
                if a.scope_type == ScopeAssignment.ScopeType.BRANCH:
                    grant.branch_ids = ids
                elif a.scope_type == ScopeAssignment.ScopeType.REGISTER:
                    grant.register_ids = ids
                    # A register-scoped member may see the branch their register is in.
                    grant.branch_ids = org_selectors.branch_ids_for_registers(ids)
                grants.append(grant)
        setattr(membership, self._cache_attr, grants)
        return grants

    def check(self, membership, code, *, branch_id=None, register_id=None):
        branch_id, register_id = _as_uuid(branch_id), _as_uuid(register_id)
        for grant in self.grants(membership):
            if not grant.has(code):
                continue
            if grant.scope_type == ScopeAssignment.ScopeType.BUSINESS:
                return True
            if branch_id is None and register_id is None:
                return True  # untargeted action (e.g. list): results are scope-filtered
            if (
                grant.scope_type == ScopeAssignment.ScopeType.BRANCH
                and branch_id in grant.branch_ids
            ):
                return True
            if grant.scope_type == ScopeAssignment.ScopeType.REGISTER:
                if register_id is not None and register_id in grant.register_ids:
                    return True
                if register_id is None and branch_id in grant.branch_ids:
                    return True
        return False

    def scope_branch_ids(self, membership, code):
        """None = all branches; otherwise the set of branch ids this permission covers."""
        if membership is None:
            return set()
        branches = set()
        for grant in self.grants(membership):
            if not grant.has(code):
                continue
            if grant.scope_type == ScopeAssignment.ScopeType.BUSINESS:
                return None
            branches |= grant.branch_ids
        return branches

    def scope_targets(self, membership, code):
        """None = everything; else (branch_ids, register_ids) the permission covers."""
        if membership is None:
            return set(), set()
        branches, registers = set(), set()
        for grant in self.grants(membership):
            if not grant.has(code):
                continue
            if grant.scope_type == ScopeAssignment.ScopeType.BUSINESS:
                return None
            if grant.scope_type == ScopeAssignment.ScopeType.BRANCH:
                branches |= grant.branch_ids
            elif grant.scope_type == ScopeAssignment.ScopeType.REGISTER:
                registers |= grant.register_ids
        return branches, registers

    def effective_permissions(self, membership):
        perms = set()
        for grant in self.grants(membership):
            if grant.grants_all:
                return set(Permission.objects.values_list("code", flat=True))
            perms |= grant.permissions
        return perms

    def has_business_scope(self, membership, code):
        return self.scope_branch_ids(membership, code) is None


evaluator = Evaluator()
