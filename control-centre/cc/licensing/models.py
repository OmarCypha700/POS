"""Plans' terms, signed licences, installation tokens and check-ins (ADR-057, ADR-058)."""

from django.db import models

from cc.registry.models import Installation
from cc.stafflog.models import AppendOnlyError


class PlanTerms(models.Model):
    """What each plan allows, in the POS's own entitlement names. Copied into every licence;
    the POS never asks for them separately."""

    plan = models.CharField(max_length=32, choices=Installation.Plan, unique=True)
    entitlements = models.JSONField(default=dict)
    updated_at = models.DateTimeField(auto_now=True)

    class Meta:
        ordering = ["plan"]
        verbose_name = "plan terms"
        verbose_name_plural = "plan terms"

    def __str__(self):
        return self.get_plan_display()


class Licence(models.Model):
    """One signed licence as issued. Kept, never changed: the history of what each
    installation was allowed."""

    installation = models.ForeignKey(
        Installation, on_delete=models.PROTECT, related_name="licences"
    )
    licence_id = models.UUIDField(unique=True)
    kid = models.CharField(max_length=32)
    plan = models.CharField(max_length=32)
    issued_at = models.DateTimeField()
    valid_until = models.DateTimeField()
    refresh_after = models.DateTimeField()
    document = models.JSONField()
    issued_by = models.CharField(max_length=150)

    class Meta:
        ordering = ["-issued_at"]
        get_latest_by = "issued_at"

    def __str__(self):
        return f"{self.installation} · {self.plan} until {self.valid_until:%Y-%m-%d}"

    def save(self, *args, **kwargs):
        if self.pk is not None:
            raise AppendOnlyError("Licences can't be changed once issued.")
        super().save(*args, **kwargs)

    def delete(self, *args, **kwargs):
        raise AppendOnlyError("Licences can't be deleted.")


class CheckInToken(models.Model):
    """The token an installation checks in with. Only its SHA-256 is kept; the token itself
    is shown once, when made."""

    installation = models.OneToOneField(
        Installation, on_delete=models.PROTECT, related_name="check_in_token"
    )
    token_hash = models.CharField(max_length=64, unique=True)
    created_at = models.DateTimeField(auto_now_add=True)

    def __str__(self):
        return f"Check-in token for {self.installation}"


class CheckIn(models.Model):
    """One check-in: exactly the fields the check-in contract allows, nothing else."""

    class Health(models.TextChoices):
        OK = "ok", "OK"
        DEGRADED = "degraded", "Degraded"

    installation = models.ForeignKey(
        Installation, on_delete=models.PROTECT, related_name="check_ins"
    )
    received_at = models.DateTimeField(auto_now_add=True, db_index=True)
    version = models.CharField(max_length=40)
    health = models.CharField(max_length=16, choices=Health)
    backup_age_hours = models.FloatField(null=True)
    licence_state = models.CharField(max_length=16)
    devices = models.PositiveIntegerField()
    businesses = models.PositiveIntegerField()
    # Step 8.6: the VPS's last restore check of a backup (hosted installations only).
    drill_age_days = models.FloatField(null=True)
    drill_ok = models.BooleanField(null=True)
    ip = models.CharField(max_length=45, blank=True)

    class Meta:
        ordering = ["-received_at"]

    def __str__(self):
        return f"{self.installation} at {self.received_at:%Y-%m-%d %H:%M}"
