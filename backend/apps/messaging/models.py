from django.db import models

from apps.platform_core.models import TenantOwnedModel


class OutboundMessage(TenantOwnedModel):
    """An email or SMS waiting to go out, or already gone (doc 30, ADR-065). Written in the
    same transaction as what it tells about, and sent afterwards by `send_messages`, so a slow
    or unreachable provider can never hold up a sale or a request. Operational, not business
    data: it is not part of a business's export."""

    class Channel(models.TextChoices):
        EMAIL = "email", "Email"
        SMS = "sms", "SMS"

    class Status(models.TextChoices):
        QUEUED = "queued", "Waiting"
        SENT = "sent", "Sent"
        FAILED = "failed", "Failed"

    channel = models.CharField(max_length=10, choices=Channel.choices)
    kind = models.CharField(max_length=60)  # what it is about, e.g. "payment_account"
    to = models.CharField(max_length=254)
    subject = models.CharField(max_length=200, blank=True, default="")
    body = models.TextField()
    # One message per person per event: asking twice for the same event queues it once.
    dedupe_key = models.CharField(max_length=200)
    status = models.CharField(max_length=10, choices=Status.choices, default=Status.QUEUED)
    attempts = models.PositiveSmallIntegerField(default=0)
    next_attempt_at = models.DateTimeField(db_index=True)
    sent_at = models.DateTimeField(null=True, blank=True)
    provider_message_id = models.CharField(max_length=80, blank=True, default="")
    error = models.CharField(max_length=300, blank=True, default="")  # never holds a key

    class Meta:
        constraints = [
            models.UniqueConstraint(fields=["tenant", "dedupe_key"], name="outbound_message_once")
        ]
        indexes = [models.Index(fields=["status", "next_attempt_at"])]
        ordering = ["created_at"]

    def __str__(self):
        return f"{self.channel} to {self.to}: {self.kind}"
