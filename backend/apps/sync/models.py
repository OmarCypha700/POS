"""Server side of device sync (doc 06 §5, doc 11 §4.2)."""

from django.db import models

from apps.platform_core.models import TenantOwnedModel


class DeviceSyncState(TenantOwnedModel):
    """What the server has received from one device."""

    device = models.OneToOneField(
        "accounts.Device", on_delete=models.PROTECT, related_name="sync_state"
    )
    highest_seq = models.PositiveBigIntegerField(default=0)
    # Sequence numbers below highest_seq not yet received (capped; see services).
    missing_seqs = models.JSONField(default=list, blank=True)
    gap_overflow = models.BooleanField(default=False)
    client_schema_version = models.PositiveIntegerField(default=0)
    last_push_at = models.DateTimeField(null=True, blank=True)
    last_pull_at = models.DateTimeField(null=True, blank=True)
    last_pull_cursor = models.PositiveBigIntegerField(default=0)


class SyncBatch(TenantOwnedModel):
    device = models.ForeignKey("accounts.Device", on_delete=models.PROTECT, related_name="+")
    client_batch_id = models.UUIDField()
    received_at = models.DateTimeField()
    event_count = models.PositiveIntegerField()
    summary = models.JSONField(default=dict)


class InboxEvent(TenantOwnedModel):
    """Every event a device pushed, with the result returned. The unique idempotency key is
    what makes retries safe: a repeated key returns the stored result, never re-applies."""

    class Status(models.TextChoices):
        PROCESSING = "processing"
        ACCEPTED = "accepted"
        ACCEPTED_WITH_CONFLICT = "accepted_with_conflict"
        REJECTED = "rejected"

    device = models.ForeignKey("accounts.Device", on_delete=models.PROTECT, related_name="+")
    membership = models.ForeignKey(
        "accounts.Membership", on_delete=models.PROTECT, related_name="+"
    )
    batch = models.ForeignKey(SyncBatch, on_delete=models.PROTECT, null=True, related_name="+")
    idempotency_key = models.CharField(max_length=100)
    event_id = models.UUIDField()
    type = models.CharField(max_length=60)
    schema_version = models.PositiveIntegerField()
    device_seq = models.PositiveBigIntegerField()
    payload = models.JSONField()
    status = models.CharField(max_length=30, choices=Status.choices)
    error_code = models.CharField(max_length=60, blank=True)
    error_detail = models.TextField(blank=True)
    result = models.JSONField(default=dict)
    received_at = models.DateTimeField()
    processed_at = models.DateTimeField(null=True, blank=True)

    class Meta:
        constraints = [
            models.UniqueConstraint(
                fields=["tenant", "idempotency_key"], name="inbox_unique_idempotency_key"
            )
        ]
        indexes = [models.Index(fields=["tenant", "device", "device_seq"])]


class HeldEvent(TenantOwnedModel):
    """An event a till sent while the business was frozen for a move (step 9.3): kept as it
    arrived and not applied. It travels with the business, and is applied once, at the new
    server (or here, if the move is abandoned)."""

    device = models.ForeignKey("accounts.Device", on_delete=models.PROTECT, related_name="+")
    membership = models.ForeignKey(
        "accounts.Membership", on_delete=models.PROTECT, related_name="+"
    )
    idempotency_key = models.CharField(max_length=100)
    device_seq = models.PositiveBigIntegerField()
    raw = models.JSONField()  # the event exactly as the till sent it
    received_at = models.DateTimeField()
    applied_at = models.DateTimeField(null=True, blank=True)
    outcome = models.CharField(max_length=30, blank=True)  # the status applying it gave

    class Meta:
        constraints = [
            models.UniqueConstraint(
                fields=["tenant", "idempotency_key"], name="held_unique_idempotency_key"
            )
        ]

    def __str__(self):
        return f"held {self.idempotency_key}"


class ConflictRecord(TenantOwnedModel):
    """Something a manager should look at. Created when a sale was accepted but broke a
    business rule (doc 06 §7). Resolution happens through normal actions (e.g. a stock
    count); this record tracks that someone looked and what they decided."""

    class Status(models.TextChoices):
        OPEN = "open"
        RESOLVED = "resolved"
        DISMISSED = "dismissed"

    class Severity(models.TextChoices):
        INFO = "info"
        WARNING = "warning"
        HIGH = "high"

    branch = models.ForeignKey(
        "organisations.Branch", on_delete=models.PROTECT, null=True, related_name="+"
    )
    type = models.CharField(max_length=40)
    severity = models.CharField(max_length=10, choices=Severity.choices)
    status = models.CharField(max_length=10, choices=Status.choices, default=Status.OPEN)
    inbox_event = models.ForeignKey(
        InboxEvent, on_delete=models.PROTECT, null=True, related_name="conflicts"
    )
    sale_id = models.UUIDField(null=True, blank=True)
    variant_id = models.UUIDField(null=True, blank=True)
    details = models.JSONField(default=dict)
    resolution_note = models.TextField(blank=True)
    resolved_by_membership_id = models.UUIDField(null=True, blank=True)
    resolved_at = models.DateTimeField(null=True, blank=True)

    class Meta:
        indexes = [models.Index(fields=["tenant", "status", "branch"])]

    @property
    def policy_branch_id(self):
        return self.branch_id
