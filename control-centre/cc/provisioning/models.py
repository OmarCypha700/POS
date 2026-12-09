"""Removing a dedicated installation needs two people (ADR-058, doc 24 §5.4): one asks, a
second confirms after the data hold ends. Each step needs a fresh code and is logged."""

from django.conf import settings
from django.db import models

from cc.registry.models import Installation


class Removal(models.Model):
    class State(models.TextChoices):
        REQUESTED = "requested", "Requested"
        CONFIRMED = "confirmed", "Confirmed by a second person"
        DONE = "done", "Done"
        CANCELLED = "cancelled", "Cancelled"

    OPEN = (State.REQUESTED, State.CONFIRMED)

    installation = models.ForeignKey(
        Installation, on_delete=models.PROTECT, related_name="removals"
    )
    state = models.CharField(max_length=16, choices=State, default=State.REQUESTED)
    reason = models.TextField()
    requested_by = models.ForeignKey(
        settings.AUTH_USER_MODEL, on_delete=models.PROTECT, related_name="+"
    )
    requested_at = models.DateTimeField(auto_now_add=True)
    confirmed_by = models.ForeignKey(
        settings.AUTH_USER_MODEL, on_delete=models.PROTECT, null=True, related_name="+"
    )
    confirmed_at = models.DateTimeField(null=True)
    closed_by = models.ForeignKey(
        settings.AUTH_USER_MODEL, on_delete=models.PROTECT, null=True, related_name="+"
    )
    closed_at = models.DateTimeField(null=True)
    close_note = models.TextField(blank=True)

    class Meta:
        ordering = ["-requested_at"]
        constraints = [
            models.UniqueConstraint(
                fields=["installation"],
                condition=models.Q(state__in=["requested", "confirmed"]),
                name="one_open_removal_per_installation",
            ),
            # The database itself refuses one person confirming their own request.
            models.CheckConstraint(
                name="removal_confirmed_by_a_second_person",
                condition=models.Q(confirmed_by__isnull=True)
                | ~models.Q(confirmed_by=models.F("requested_by")),
            ),
        ]
        permissions = [
            ("provision_installation", "Can issue a provisioning spec (with its secrets)"),
            ("request_removal", "Can ask for an installation to be removed"),
            ("confirm_removal", "Can confirm and finish another person's removal request"),
        ]

    def __str__(self):
        return f"Removal of {self.installation} ({self.get_state_display()})"
