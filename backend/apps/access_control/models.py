"""RBAC: permissions, roles, and scoped role assignments (doc 05 §3.3, §7)."""

from django.db import models

from apps.platform_core.models import (
    TenantOwnedModel,
    TenantScopedManager,
    TimestampedModel,
    UUIDModel,
)


class Permission(models.Model):
    """Static catalogue, seeded from each module's policies.PERMISSIONS."""

    code = models.CharField(max_length=100, primary_key=True)
    module = models.CharField(max_length=50)
    description = models.CharField(max_length=200)

    def __str__(self):
        return self.code


class Role(UUIDModel, TimestampedModel):
    """tenant = NULL: platform template, copied into each tenant at sign-up so owners can
    customise their copy. A tenant's roles are visible only inside that tenant."""

    tenant = models.ForeignKey(
        "organisations.Tenant", on_delete=models.PROTECT, null=True, blank=True, related_name="+"
    )
    name = models.CharField(max_length=100)
    description = models.CharField(max_length=300, blank=True)
    template_code = models.CharField(max_length=50, blank=True)
    is_system = models.BooleanField(default=False)  # cannot be edited (Business Owner)
    grants_all = models.BooleanField(default=False)  # owner: every permission, incl. future ones
    # Template permissions this tenant copy has already been given. New template permissions
    # are added once; ones the owner removed are not re-added (services.sync_template_roles).
    template_permissions_offered = models.JSONField(default=list, blank=True)
    permissions = models.ManyToManyField(Permission, through="RolePermission", related_name="+")

    objects = TenantScopedManager()
    all_tenants = models.Manager()

    class Meta:
        base_manager_name = "all_tenants"
        constraints = [models.UniqueConstraint(fields=["tenant", "name"], name="role_unique_name")]

    def __str__(self):
        return self.name


class RolePermission(UUIDModel):
    role = models.ForeignKey(Role, on_delete=models.CASCADE, related_name="role_permissions")
    permission = models.ForeignKey(Permission, on_delete=models.PROTECT, related_name="+")
    # Limits such as {"max_discount_pct": "10"}; evaluated by later phases (approvals).
    conditions = models.JSONField(default=dict, blank=True)

    class Meta:
        constraints = [
            models.UniqueConstraint(fields=["role", "permission"], name="role_permission_unique")
        ]


class ScopeAssignment(TenantOwnedModel):
    """Membership X holds Role Y over scope Z."""

    class ScopeType(models.TextChoices):
        BUSINESS = "business"  # every branch and register
        BRANCH = "branch"  # the branches in scope_ids
        REGISTER = "register"  # the registers in scope_ids

    membership = models.ForeignKey(
        "accounts.Membership", on_delete=models.CASCADE, related_name="assignments"
    )
    role = models.ForeignKey(Role, on_delete=models.PROTECT, related_name="+")
    scope_type = models.CharField(max_length=20, choices=ScopeType.choices)
    # JSON list of UUID strings; portable across SQLite and PostgreSQL.
    scope_ids = models.JSONField(default=list, blank=True)

    class Meta:
        constraints = [
            models.UniqueConstraint(
                fields=["membership", "role", "scope_type"], name="assignment_unique"
            )
        ]
