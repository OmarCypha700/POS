"""Plans and entitlements as data (PRD §5.1: limits configurable by plan, not hard-coded)."""

from django.db import models

from apps.platform_core.models import TenantOwnedModel, TimestampedModel, UUIDModel


class Plan(UUIDModel, TimestampedModel):
    code = models.CharField(max_length=50, unique=True)
    name = models.CharField(max_length=100)
    version = models.PositiveIntegerField(default=1)
    is_active = models.BooleanField(default=True)

    def __str__(self):
        return self.code


class Entitlement(UUIDModel):
    plan = models.ForeignKey(Plan, on_delete=models.CASCADE, related_name="entitlements")
    key = models.CharField(max_length=100)  # e.g. "limits.branches", "features.cloud_sync"
    value = models.JSONField(null=True)  # int limit, null = unlimited, bool for features

    class Meta:
        constraints = [
            models.UniqueConstraint(fields=["plan", "key"], name="entitlement_unique_plan_key")
        ]


class TenantSubscription(TenantOwnedModel):
    class Status(models.TextChoices):
        ACTIVE = "active"
        PAST_DUE = "past_due"
        CANCELLED = "cancelled"

    plan = models.ForeignKey(Plan, on_delete=models.PROTECT, related_name="+")
    status = models.CharField(max_length=20, choices=Status.choices, default=Status.ACTIVE)
    period_start = models.DateTimeField(null=True, blank=True)
    period_end = models.DateTimeField(null=True, blank=True)
    overrides = models.JSONField(default=dict, blank=True)  # per-tenant entitlement overrides

    class Meta:
        constraints = [
            models.UniqueConstraint(fields=["tenant"], name="subscription_one_per_tenant")
        ]
