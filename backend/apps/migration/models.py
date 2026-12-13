"""What this installation remembers about businesses that moved here (step 9.2)."""

from django.db import models

from apps.platform_core.models import TimestampedModel, UUIDModel


class Arrival(UUIDModel, TimestampedModel):
    """One business imported onto this installation: which packages were applied, so that a
    delta is only applied where it fits, and whether the move has been finished. It has a
    `tenant_id`, so row-level security shows it only with that business in scope."""

    tenant_id = models.UUIDField(unique=True)
    # Oldest first: {migration_id, kind, change_seq_to, exported_at, applied_at}.
    packages = models.JSONField(default=list)
    # The plan the business ran on at the source, as the newest package says.
    plan_code = models.CharField(max_length=50, blank=True)
    # The audit trail's head after the last package. If it has moved on, the business has
    # been used here and a delta would collide with what was done.
    audit_seq = models.PositiveBigIntegerField(default=0)
    audit_hash = models.CharField(max_length=64, default="0" * 64)
    finished_at = models.DateTimeField(null=True, blank=True)

    def __str__(self):
        return f"arrival of {self.tenant_id}"


class MoveReport(UUIDModel, TimestampedModel):
    """The reconciliation report of one package (step 9.6): kept on the server that took it
    in, and, once given to it, on the server the business left. It has a `tenant_id`, so it
    is scoped by row-level security and deleted with the business."""

    tenant_id = models.UUIDField(db_index=True)
    migration_id = models.UUIDField()
    side = models.CharField(max_length=11)  # "destination" or "source"
    data = models.JSONField()

    class Meta:
        constraints = [
            models.UniqueConstraint(
                fields=["tenant_id", "migration_id"], name="move_report_once_per_package"
            )
        ]

    def __str__(self):
        return f"report of {self.migration_id}"
