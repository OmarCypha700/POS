"""Append-only audit events with a per-tenant hash chain (ADR-026, ADR-041)."""

from django.db import models

from apps.platform_core.models import TenantOwnedModel, TenantScopedManager, TenantScopedQuerySet


class AppendOnlyError(RuntimeError):
    pass


class AuditQuerySet(TenantScopedQuerySet):
    def update(self, **kwargs):
        raise AppendOnlyError("Audit events cannot be updated")

    def delete(self):
        raise AppendOnlyError("Audit events cannot be deleted")


class AuditManager(TenantScopedManager):
    _queryset_class = AuditQuerySet


class AuditEvent(TenantOwnedModel):
    seq = models.PositiveBigIntegerField()
    occurred_at = models.DateTimeField()
    action = models.CharField(max_length=100)
    target_type = models.CharField(max_length=100)
    target_id = models.CharField(max_length=64, blank=True)
    # Plain ids rather than FKs: the audit log must outlive, and never constrain, the
    # records it describes.
    actor_membership_id = models.UUIDField(null=True, blank=True)
    device_id = models.UUIDField(null=True, blank=True)
    branch_id = models.UUIDField(null=True, blank=True)
    approval_request_id = models.UUIDField(null=True, blank=True)
    before = models.JSONField(null=True, blank=True)
    after = models.JSONField(null=True, blank=True)
    reason = models.TextField(blank=True)
    correlation_id = models.CharField(max_length=64, blank=True)
    prev_hash = models.CharField(max_length=64)
    hash = models.CharField(max_length=64)

    objects = AuditManager()
    all_tenants = models.Manager.from_queryset(AuditQuerySet)()

    class Meta:
        base_manager_name = "all_tenants"
        constraints = [
            models.UniqueConstraint(fields=["tenant", "seq"], name="audit_unique_tenant_seq")
        ]
        indexes = [
            models.Index(fields=["tenant", "target_type", "target_id"]),
            models.Index(fields=["tenant", "occurred_at"]),
        ]

    def save(self, *args, **kwargs):
        if not self._state.adding:
            raise AppendOnlyError("Audit events cannot be updated")
        super().save(*args, **kwargs)

    def delete(self, *args, **kwargs):
        raise AppendOnlyError("Audit events cannot be deleted")


class AuditChainHead(models.Model):
    """One row per tenant holding the latest seq and hash; locked while appending."""

    tenant = models.OneToOneField(
        "organisations.Tenant", on_delete=models.PROTECT, primary_key=True, related_name="+"
    )
    last_seq = models.PositiveBigIntegerField(default=0)
    last_hash = models.CharField(max_length=64, default="0" * 64)

    def __str__(self):
        return f"chain head {self.tenant_id} @ {self.last_seq}"
