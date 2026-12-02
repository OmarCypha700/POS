"""RBAC commands with the privilege-escalation guard (doc 05 §7).

Guard rules:
1. A member can only grant permissions they hold themselves (roles they create, edit or
   assign must be a subset of their own effective permissions).
2. A member whose own scope is limited to some branches can only assign roles within those
   branches, never business-wide.
3. Only an owner can grant or remove the Business Owner role or change an owner's access.
4. Nobody can change their own role assignments.
5. A business always keeps at least one active owner.
"""

from importlib import import_module

from django.apps import apps as django_apps
from django.db import transaction

from apps.accounts import services as account_services
from apps.accounts.models import Membership
from apps.audit import services as audit
from apps.organisations.models import Branch, Register
from apps.platform_core.context import platform_scope
from apps.platform_core.errors import ConflictError, DomainError, PermissionDeniedError

from .evaluator import evaluator
from .models import Permission, Role, RolePermission, ScopeAssignment
from .templates import OWNER, ROLE_TEMPLATES

MANAGE_MEMBERS = "access_control.member.edit"

# ---------------------------------------------------------------- seeding


def collect_permission_catalogue():
    """(code, description) pairs declared in every installed app's policies.py."""
    catalogue = {}
    for config in django_apps.get_app_configs():
        if not config.name.startswith("apps."):
            continue
        try:
            module = import_module(f"{config.name}.policies")
        except ModuleNotFoundError:
            continue
        for code, description in getattr(module, "PERMISSIONS", []):
            catalogue[code] = description
    return catalogue


def seed_permissions():
    for code, description in collect_permission_catalogue().items():
        Permission.objects.update_or_create(
            code=code, defaults={"module": code.split(".")[0], "description": description}
        )


def _set_role_permissions(role, codes):
    RolePermission.objects.filter(role=role).exclude(permission_id__in=codes).delete()
    existing = set(RolePermission.objects.filter(role=role).values_list("permission_id", flat=True))
    RolePermission.objects.bulk_create(
        [RolePermission(role=role, permission_id=c) for c in sorted(set(codes) - existing)]
    )


def seed_role_templates():
    """Platform-level templates (tenant NULL). Kept in sync with templates.py."""
    known = set(Permission.objects.values_list("code", flat=True))
    with platform_scope():
        for code, spec in ROLE_TEMPLATES.items():
            missing = set(spec["permissions"]) - known
            if missing:
                raise RuntimeError(f"Role template {code} references unknown permissions {missing}")
            role, _ = Role.all_tenants.update_or_create(
                tenant=None,
                template_code=code,
                defaults={
                    "name": spec["name"],
                    "description": spec["description"],
                    "is_system": spec.get("is_system", False),
                    "grants_all": spec.get("grants_all", False),
                },
            )
            _set_role_permissions(role, spec["permissions"])


@transaction.atomic
def copy_role_templates():
    """Give the tenant in context its own editable copy of every template role."""
    roles = {}
    for template in Role.all_tenants.filter(tenant__isnull=True).prefetch_related(
        "role_permissions"
    ):
        template_perms = list(template.role_permissions.all())
        role = Role(
            name=template.name,
            description=template.description,
            template_code=template.template_code,
            is_system=template.is_system,
            grants_all=template.grants_all,
            template_permissions_offered=sorted(rp.permission_id for rp in template_perms),
        )
        role.tenant_id = _current_tenant_or_fail()
        role.save()
        RolePermission.objects.bulk_create(
            [
                RolePermission(role=role, permission_id=rp.permission_id, conditions=rp.conditions)
                for rp in template_perms
            ]
        )
        roles[template.template_code] = role
    return roles


def sync_template_roles():
    """Give existing tenant copies of template roles any permission newly added to the
    template. Runs after migrations. Permissions an owner removed from their copy are not
    added back, because they were already offered once. Each addition is audited."""
    from apps.platform_core.context import tenant_context

    with platform_scope():
        templates = {
            t.template_code: set(t.role_permissions.values_list("permission_id", flat=True))
            for t in Role.all_tenants.filter(tenant__isnull=True, grants_all=False)
        }
        copies = list(
            Role.all_tenants.filter(tenant__isnull=False, template_code__in=list(templates))
        )
    for role in copies:
        offered = set(role.template_permissions_offered)
        new = templates[role.template_code] - offered
        if not new:
            continue
        with tenant_context(role.tenant_id), transaction.atomic():
            existing = set(role.role_permissions.values_list("permission_id", flat=True))
            RolePermission.objects.bulk_create(
                [RolePermission(role=role, permission_id=c) for c in sorted(new - existing)]
            )
            role.template_permissions_offered = sorted(offered | new)
            role.save(update_fields=["template_permissions_offered", "updated_at"])
            audit.record(
                action="role.template_updated",
                target_type="role",
                target_id=role.id,
                after={"added_permissions": sorted(new - existing)},
                reason="New permissions added to the role template",
            )


def _current_tenant_or_fail():
    from apps.platform_core.context import TenantContextMissing, current_tenant_id

    tenant_id = current_tenant_id()
    if tenant_id is None:
        raise TenantContextMissing("Role creation needs a tenant context")
    return tenant_id


# ---------------------------------------------------------------- guard helpers


def is_owner(membership):
    return ScopeAssignment.objects.filter(
        membership=membership, role__template_code=OWNER, role__is_system=True
    ).exists()


def _role_codes(role):
    if role.grants_all:
        return set(Permission.objects.values_list("code", flat=True))
    return set(role.role_permissions.values_list("permission_id", flat=True))


def _require_subset(actor, codes):
    held = evaluator.effective_permissions(actor)
    extra = set(codes) - held
    if extra:
        raise PermissionDeniedError(
            "You cannot grant permissions you do not hold.",
            code="privilege_escalation",
            extra={"permissions": sorted(extra)},
        )


def _validate_scope(scope_type, scope_ids):
    ids = [str(i) for i in scope_ids or []]
    if scope_type == ScopeAssignment.ScopeType.BUSINESS:
        return []
    if not ids:
        raise DomainError("Choose at least one branch or register.", code="scope_required")
    model = Branch if scope_type == ScopeAssignment.ScopeType.BRANCH else Register
    found = {str(pk) for pk in model.objects.filter(pk__in=ids).values_list("pk", flat=True)}
    if found != set(ids):
        raise DomainError("Unknown branch or register in scope.", code="unknown_scope")
    return sorted(ids)


def _require_scope_within_actor(actor, scope_type, scope_ids):
    actor_branches = evaluator.scope_branch_ids(actor, MANAGE_MEMBERS)
    if actor_branches is None:
        return
    if scope_type == ScopeAssignment.ScopeType.BUSINESS:
        raise PermissionDeniedError(
            "You can only assign access within your own branches.", code="scope_escalation"
        )
    if scope_type == ScopeAssignment.ScopeType.BRANCH:
        target_branches = {str(i) for i in scope_ids}
    else:
        target_branches = {
            str(b)
            for b in Register.objects.filter(pk__in=scope_ids).values_list("branch_id", flat=True)
        }
    if not target_branches <= {str(b) for b in actor_branches}:
        raise PermissionDeniedError(
            "You can only assign access within your own branches.", code="scope_escalation"
        )


def _require_can_manage(actor, membership):
    if actor.pk == membership.pk:
        raise PermissionDeniedError("You cannot change your own access.", code="self_change")
    if is_owner(membership) and not is_owner(actor):
        raise PermissionDeniedError(
            "Only an owner can change an owner's access.", code="owner_only"
        )


def _assignment_snapshot(a):
    return {
        "role_id": str(a.role_id),
        "role_name": a.role.name,
        "scope_type": a.scope_type,
        "scope_ids": a.scope_ids,
    }


# ---------------------------------------------------------------- assignments


@transaction.atomic
def grant_owner(membership):
    """Used once at sign-up: make the founding member the Business Owner."""
    role = Role.objects.get(template_code=OWNER, is_system=True)
    assignment = ScopeAssignment.objects.create(
        membership=membership, role=role, scope_type=ScopeAssignment.ScopeType.BUSINESS
    )
    audit.record(
        action="role.assigned",
        target_type="membership",
        target_id=membership.id,
        actor=membership,
        after=_assignment_snapshot(assignment),
    )
    return assignment


@transaction.atomic
def assign_role(*, actor, membership, role, scope_type, scope_ids=None):
    _require_can_manage(actor, membership)
    if role.template_code == OWNER and role.is_system and not is_owner(actor):
        raise PermissionDeniedError("Only an owner can grant ownership.", code="owner_only")
    _require_subset(actor, _role_codes(role))
    scope_ids = _validate_scope(scope_type, scope_ids)
    _require_scope_within_actor(actor, scope_type, scope_ids)
    if ScopeAssignment.objects.filter(
        membership=membership, role=role, scope_type=scope_type
    ).exists():
        raise ConflictError(
            "This member already has that role and scope.", code="duplicate_assignment"
        )
    assignment = ScopeAssignment.objects.create(
        membership=membership, role=role, scope_type=scope_type, scope_ids=scope_ids
    )
    audit.record(
        action="role.assigned",
        target_type="membership",
        target_id=membership.id,
        actor=actor,
        after=_assignment_snapshot(assignment),
    )
    return assignment


def _another_active_owner_exists(membership):
    """True if an active owner other than `membership` would remain."""
    return (
        ScopeAssignment.objects.filter(
            role__template_code=OWNER,
            role__is_system=True,
            membership__status=Membership.Status.ACTIVE,
        )
        .exclude(membership=membership)
        .exists()
    )


def _require_owner_remains(membership):
    if not _another_active_owner_exists(membership):
        raise ConflictError("A business must keep at least one owner.", code="last_owner")


@transaction.atomic
def remove_assignment(*, actor, assignment):
    membership = assignment.membership
    _require_can_manage(actor, membership)
    if assignment.role.template_code == OWNER and assignment.role.is_system:
        _require_owner_remains(membership)
    before = _assignment_snapshot(assignment)
    assignment.delete()
    audit.record(
        action="role.unassigned",
        target_type="membership",
        target_id=membership.id,
        actor=actor,
        before=before,
    )


@transaction.atomic
def set_member_status(*, actor, membership, status):
    _require_can_manage(actor, membership)
    if status != Membership.Status.ACTIVE and is_owner(membership):
        _require_owner_remains(membership)
    return account_services.set_membership_status(membership, status, actor=actor)


@transaction.atomic
def add_member(
    *,
    actor,
    organisation,
    display_name,
    password=None,
    email=None,
    phone=None,
    role,
    scope_type,
    scope_ids=None,
):
    """Add a staff member and their first role. An existing account (by email or phone) is
    linked without changing its password."""
    if not email and not phone:
        raise DomainError("Provide an email address or phone number.", code="identifier_required")
    user = account_services.find_user(email or phone)
    if user is None:
        if not password:
            raise DomainError("A password is required for a new account.", code="password_required")
        user = account_services.create_user(
            password=password, email=email, phone=phone, display_name=display_name
        )
    membership = account_services.create_membership(
        user=user, organisation=organisation, actor=actor
    )
    assign_role(
        actor=actor, membership=membership, role=role, scope_type=scope_type, scope_ids=scope_ids
    )
    return membership


# ---------------------------------------------------------------- roles


def _role_snapshot(role):
    return {
        "name": role.name,
        "description": role.description,
        "permissions": sorted(role.role_permissions.values_list("permission_id", flat=True)),
    }


def _validate_codes(codes):
    codes = set(codes)
    unknown = codes - set(Permission.objects.filter(code__in=codes).values_list("code", flat=True))
    if unknown:
        raise DomainError(
            "Unknown permissions.",
            code="unknown_permission",
            extra={"permissions": sorted(unknown)},
        )
    return codes


def _ensure_unique_role_name(name, exclude_id=None):
    qs = Role.objects.filter(name=name)
    if exclude_id:
        qs = qs.exclude(pk=exclude_id)
    if qs.exists():
        raise ConflictError(f"A role named '{name}' already exists.", code="duplicate_name")


@transaction.atomic
def create_role(*, actor, name, description="", permissions=()):
    codes = _validate_codes(permissions)
    _require_subset(actor, codes)
    _ensure_unique_role_name(name)
    role = Role(name=name, description=description)
    role.tenant_id = _current_tenant_or_fail()
    role.save()
    _set_role_permissions(role, codes)
    audit.record(
        action="role.created",
        target_type="role",
        target_id=role.id,
        actor=actor,
        after=_role_snapshot(role),
    )
    return role


@transaction.atomic
def update_role(role, *, actor, name=None, description=None, permissions=None):
    if role.is_system:
        raise PermissionDeniedError("This role cannot be edited.", code="system_role")
    before = _role_snapshot(role)
    if permissions is not None:
        codes = _validate_codes(permissions)
        # Removing permissions is always allowed; adding requires holding them.
        _require_subset(actor, codes - set(before["permissions"]))
        _set_role_permissions(role, codes)
    if name is not None and name != role.name:
        _ensure_unique_role_name(name, exclude_id=role.id)
        role.name = name
    if description is not None:
        role.description = description
    role.save()
    audit.record(
        action="role.updated",
        target_type="role",
        target_id=role.id,
        actor=actor,
        before=before,
        after=_role_snapshot(role),
    )
    return role
