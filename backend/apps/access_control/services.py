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

from decimal import Decimal
from importlib import import_module

from django.apps import apps as django_apps
from django.db import transaction
from django.db.models import Q

from apps.accounts import selectors as account_selectors
from apps.accounts import services as account_services
from apps.accounts import two_step as account_two_step
from apps.accounts.models import Membership
from apps.audit import services as audit
from apps.organisations import selectors as org_selectors
from apps.organisations import services as org_services
from apps.organisations.models import Branch, Register
from apps.platform_core.context import platform_scope
from apps.platform_core.errors import ConflictError, DomainError, PermissionDeniedError

from .evaluator import evaluator
from .models import Permission, Role, RolePermission, ScopeAssignment
from .templates import OWNER, ROLE_TEMPLATES

MANAGE_MEMBERS = "access_control.member.edit"

# A limited permission added to a role by hand starts at the safe end of its limit, never at
# "no limit" (an empty condition): e.g. a discount limit of 0% (step 4.3).
NEW_PERMISSION_CONDITIONS = {"sales.discount.give": {"max_percent": "0"}}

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
        [
            RolePermission(
                role=role, permission_id=c, conditions=NEW_PERMISSION_CONDITIONS.get(c, {})
            )
            for c in sorted(set(codes) - existing)
        ]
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
            conditions = spec.get("conditions", {})
            for rp in RolePermission.objects.filter(role=role):
                wanted = conditions.get(rp.permission_id, {})
                if rp.conditions != wanted:
                    rp.conditions = wanted
                    rp.save(update_fields=["conditions"])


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
            t.template_code: dict(t.role_permissions.values_list("permission_id", "conditions"))
            for t in Role.all_tenants.filter(tenant__isnull=True, grants_all=False)
        }
        copies = list(
            Role.all_tenants.filter(tenant__isnull=False, template_code__in=list(templates))
        )
    for role in copies:
        offered = set(role.template_permissions_offered)
        template = templates[role.template_code]
        new = set(template) - offered
        if not new:
            continue
        with tenant_context(role.tenant_id), transaction.atomic():
            existing = set(role.role_permissions.values_list("permission_id", flat=True))
            RolePermission.objects.bulk_create(
                [
                    # With the template's conditions, e.g. a discount limit (step 4.3): a
                    # permission added without its limit would mean "no limit".
                    RolePermission(role=role, permission_id=c, conditions=template[c] or {})
                    for c in sorted(new - existing)
                ]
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


def set_member_password(*, actor, membership, password):
    """A manager gives a staff member a new password (they forgot theirs). Not allowed for an
    account that is also used for another business: that business's data is not ours to
    open."""
    _require_can_manage(actor, membership)
    if account_selectors.belongs_to_other_business(membership.user, membership.tenant_id):
        raise PermissionDeniedError(
            "This person also uses their account for another business, so only they can "
            "change its password.",
            code="shared_account",
        )
    account_services.set_password(membership.user, password, actor=actor)


def lift_member_pause(*, actor, membership):
    """Let a staff member sign in again before their pause after wrong passwords ends
    (step 5.6, D-P9). Like a new password: not an owner's unless you are one, and not for an
    account also used for another business (the pause protects that business too)."""
    _require_can_manage(actor, membership)
    if account_selectors.belongs_to_other_business(membership.user, membership.tenant_id):
        raise PermissionDeniedError(
            "This person also uses their account for another business, so the pause cannot be "
            "lifted here; it ends by itself after 15 minutes.",
            code="shared_account",
        )
    account_services.lift_pause(membership, actor=actor)


def reset_member_two_step(*, actor, membership):
    """Turn off a staff member's two-step sign-in (they lost their phone); they set it up
    again. Like a new password: not your own (use your profile), an owner's only by an owner,
    and not for an account also used for another business."""
    _require_can_manage(actor, membership)
    if account_selectors.belongs_to_other_business(membership.user, membership.tenant_id):
        raise PermissionDeniedError(
            "This person also uses their account for another business, so only they can "
            "change its two-step sign-in.",
            code="shared_account",
        )
    account_two_step.reset_for(membership, actor=actor)


def two_step_requirement():
    return org_selectors.two_step_for()


def set_two_step_requirement(*, actor, organisation, permissions):
    """Who must use two-step sign-in: everyone holding any of these permissions."""
    known = set(Permission.objects.values_list("code", flat=True))
    unknown = sorted(set(permissions) - known)
    if unknown:
        raise DomainError(
            f"Unknown permissions: {', '.join(unknown)}.",
            code="invalid_value",
        )
    return org_services.set_two_step_for(organisation, permissions, actor=actor)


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


# Permissions that only the owner role holds. They cannot be added to any other role, so a
# manager cannot be given them by mistake, or by a stolen session (ADR-063).
OWNER_ONLY = frozenset({"payments.account.manage"})


def _validate_codes(codes):
    codes = set(codes)
    unknown = codes - set(Permission.objects.filter(code__in=codes).values_list("code", flat=True))
    if unknown:
        raise DomainError(
            "Unknown permissions.",
            code="unknown_permission",
            extra={"permissions": sorted(unknown)},
        )
    owner_only = codes & OWNER_ONLY
    if owner_only:
        raise PermissionDeniedError(
            "Only the owner can hold this permission; it cannot be added to a role.",
            code="owner_only_permission",
            extra={"permissions": sorted(owner_only)},
        )
    return codes


def _ensure_unique_role_name(name, exclude_id=None):
    qs = Role.objects.filter(name=name)
    if exclude_id:
        qs = qs.exclude(pk=exclude_id)
    if qs.exists():
        raise ConflictError(f"A role named '{name}' already exists.", code="duplicate_name")


def _catalogue_codes():
    return sorted(Permission.objects.values_list("code", flat=True))


def _require_editable(role):
    """The owner role never changes; the other built-in roles (copies of the templates) are
    read-only too (D-P1): copy one to make your own. Their discount limits can still be set
    (set_permission_limit), as before."""
    if role.is_system:
        raise PermissionDeniedError("This role cannot be edited.", code="system_role")
    if role.template_code:
        raise PermissionDeniedError(
            "Built-in roles cannot be changed. Copy it to make your own.", code="template_role"
        )


@transaction.atomic
def create_role(*, actor, name, description="", permissions=()):
    codes = _validate_codes(permissions)
    _require_subset(actor, codes)
    _ensure_unique_role_name(name)
    # For a custom role, template_permissions_offered is the permission list it was made
    # against: any permission added to the system later is "new since you made this role".
    role = Role(name=name, description=description, template_permissions_offered=_catalogue_codes())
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


def _capped(actor, code, conditions):
    """A limited permission copied from another role, capped at the copier's own limit."""
    key = next(iter(NEW_PERMISSION_CONDITIONS.get(code, {})), None)
    if key is None:
        return dict(conditions)
    own = evaluator.limit(actor, code, key)
    value = conditions.get(key)
    if own is not None and (value is None or Decimal(str(value)) > own):
        return {**conditions, key: str(own)}
    return dict(conditions)


@transaction.atomic
def copy_role(source, *, actor, name, description=None):
    """A new custom role with the same permissions and limits as `source` (D-P1). Limits
    above the copier's own are lowered to theirs; the owner role cannot be copied."""
    if source.grants_all:
        raise PermissionDeniedError(
            "The owner role cannot be copied. Copy the General Manager role instead.",
            code="system_role",
        )
    held = dict(source.role_permissions.values_list("permission_id", "conditions"))
    _require_subset(actor, held)
    _ensure_unique_role_name(name)
    role = Role(
        name=name,
        description=source.description if description is None else description,
        template_permissions_offered=_catalogue_codes(),
    )
    role.tenant_id = _current_tenant_or_fail()
    role.save()
    RolePermission.objects.bulk_create(
        [
            RolePermission(role=role, permission_id=code, conditions=_capped(actor, code, c or {}))
            for code, c in sorted(held.items())
        ]
    )
    audit.record(
        action="role.created",
        target_type="role",
        target_id=role.id,
        actor=actor,
        after={**_role_snapshot(role), "copied_from": source.name},
    )
    return role


def people_with_role(role):
    """Active people who have this role somewhere."""
    return (
        ScopeAssignment.objects.filter(role=role, membership__status=Membership.Status.ACTIVE)
        .values("membership_id")
        .distinct()
        .count()
    )


@transaction.atomic
def delete_role(role, *, actor):
    """Only a custom role that nobody has (people whose access is off included: their records
    name it)."""
    _require_editable(role)
    if ScopeAssignment.objects.filter(role=role).exists():
        raise ConflictError(
            "People have this role. Give them another role first.", code="role_in_use"
        )
    before = _role_snapshot(role)
    role_id = role.id
    role.delete()
    audit.record(
        action="role.deleted", target_type="role", target_id=role_id, actor=actor, before=before
    )


def roles_holding(code):
    """Names of this business's roles that hold a permission, the owner's included."""
    rows = Role.objects.filter(Q(grants_all=True) | Q(role_permissions__permission_id=code))
    return sorted(set(rows.values_list("name", flat=True)))


def roles_with_limit(code, key):
    """(role, limit) for each role that holds a limited permission; limit None = no limit.
    The owner's role (every permission, no limit) is left out."""
    rows = (
        RolePermission.objects.filter(
            permission_id=code, role__in=Role.objects.filter(grants_all=False)
        )
        .select_related("role")
        .order_by("role__name")
    )
    return [(rp.role, rp.conditions.get(key)) for rp in rows]


@transaction.atomic
def set_permission_limit(role, *, actor, code, key, value):
    """Change the limit a role has under a permission (e.g. the discount limit, step 4.3).
    `value` None = no limit. Nobody can give a role more than they may do themselves."""
    if role.is_system:
        raise PermissionDeniedError("This role cannot be edited.", code="system_role")
    rp = RolePermission.objects.select_for_update().filter(role=role, permission_id=code).first()
    if rp is None:
        raise DomainError(
            "This role does not have that permission.", code="not_found", status_code=404
        )
    own = evaluator.limit(actor, code, key)
    if own is not None and (value is None or value > own):
        raise PermissionDeniedError(
            "You cannot give a role more than you may do yourself.",
            code="privilege_escalation",
        )
    before = dict(rp.conditions)
    conditions = {k: v for k, v in before.items() if k != key}
    if value is not None:
        conditions[key] = str(value)
    rp.conditions = conditions
    rp.save(update_fields=["conditions"])
    audit.record(
        action="role.limit_changed",
        target_type="role",
        target_id=role.id,
        actor=actor,
        before={"permission": code, "conditions": before},
        after={"permission": code, "conditions": conditions},
    )
    return rp


@transaction.atomic
def update_role(role, *, actor, name=None, description=None, permissions=None):
    _require_editable(role)
    before = _role_snapshot(role)
    if permissions is not None:
        codes = _validate_codes(permissions)
        # Removing permissions is always allowed; adding requires holding them.
        _require_subset(actor, codes - set(before["permissions"]))
        _set_role_permissions(role, codes)
        # The editor has now seen every permission there is: none is "new" any more.
        role.template_permissions_offered = _catalogue_codes()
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
