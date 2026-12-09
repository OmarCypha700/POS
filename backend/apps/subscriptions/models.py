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


class InstalledLicence(UUIDModel):
    """A licence this installation has accepted (ADR-057). Installation-wide, not one
    business's: a local server or dedicated installation holds exactly one business. Kept,
    never changed; the newest by issue time is the one in force."""

    class Source(models.TextChoices):
        CHECK_IN = "check_in"
        FILE = "file"

    licence_id = models.UUIDField(unique=True)
    kid = models.CharField(max_length=32)
    plan = models.CharField(max_length=50)
    entitlements = models.JSONField()
    issued_at = models.DateTimeField()
    valid_until = models.DateTimeField()
    refresh_after = models.DateTimeField()
    document = models.JSONField()
    source = models.CharField(max_length=16, choices=Source.choices)
    installed_at = models.DateTimeField(auto_now_add=True)

    class Meta:
        ordering = ["-issued_at"]
        get_latest_by = "issued_at"

    def __str__(self):
        return f"{self.plan} licence until {self.valid_until:%Y-%m-%d}"


class LicenceClock(UUIDModel):
    """The latest time this installation has seen: from its own clock, a licence's issue time
    or the control centre's reply. Only ever moves forward, so a clock set back can't make
    an expired licence valid again. One row (`singleton`)."""

    singleton = models.BooleanField(default=True, unique=True, editable=False)
    latest_seen = models.DateTimeField()

    def __str__(self):
        return f"Latest time seen: {self.latest_seen:%Y-%m-%d %H:%M}"
