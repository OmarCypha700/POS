"""Customers, the servers we run, and the installations on them (ADR-058). Nothing here is a
shop's own data: no sales, products or shoppers."""

import re
import uuid
from datetime import timedelta

from django.core.exceptions import ValidationError
from django.core.validators import RegexValidator
from django.db import models
from django.utils import timezone

from cc.stafflog.models import AppendOnlyError

# The same rules as deploy/render.py, so a record here always renders.
SLUG = RegexValidator(
    re.compile(r"^[a-z][a-z0-9-]{1,38}[a-z0-9]$"),
    "3-40 lower-case letters, digits and dashes, starting with a letter.",
)
DOMAIN = RegexValidator(
    re.compile(r"^(?=.{4,253}$)([a-z0-9]([a-z0-9-]{0,61}[a-z0-9])?\.)+[a-z]{2,63}$"),
    "A lower-case host name such as kumasi-mart.example.com.",
)
VERSION = RegexValidator(
    re.compile(r"^[0-9]+\.[0-9]+\.[0-9]+([.-][A-Za-z0-9]+)*$"), "A version such as 1.4.0."
)
HOLD_DAYS = 90  # D8-6: data kept 90 days after a customer leaves


class Customer(models.Model):
    class Status(models.TextChoices):
        ACTIVE = "active", "Active"
        LEFT = "left", "Left"

    name = models.CharField(max_length=200)
    contact_name = models.CharField(max_length=200, blank=True)
    # Entered by staff from what the customer gave; never made up.
    contact_email = models.EmailField(blank=True)
    contact_phone = models.CharField(max_length=40, blank=True)
    country = models.CharField(max_length=2, default="GH", help_text="ISO country code")
    status = models.CharField(max_length=16, choices=Status, default=Status.ACTIVE)
    created_at = models.DateTimeField(auto_now_add=True)
    updated_at = models.DateTimeField(auto_now=True)

    class Meta:
        ordering = ["name"]

    def __str__(self):
        return self.name


class Vps(models.Model):
    class State(models.TextChoices):
        READY = "ready", "Ready for customers"
        FULL = "full", "Full: no new customers"
        DRAINING = "draining", "Moving customers off"
        RETIRED = "retired", "Retired"

    name = models.CharField(max_length=64, unique=True, validators=[SLUG])
    provider = models.CharField(max_length=100, blank=True)
    region = models.CharField(max_length=100, blank=True)
    ipv4 = models.GenericIPAddressField(protocol="IPv4", unique=True)
    ssh_host = models.CharField(
        max_length=253, blank=True, help_text="Host name staff use for SSH (keys only)."
    )
    cpus = models.PositiveSmallIntegerField()
    memory_mb = models.PositiveIntegerField()
    disk_gb = models.PositiveIntegerField()
    state = models.CharField(max_length=16, choices=State, default=State.READY)
    notes = models.TextField(blank=True)
    created_at = models.DateTimeField(auto_now_add=True)

    class Meta:
        ordering = ["name"]
        verbose_name = "VPS"
        verbose_name_plural = "VPS inventory"

    def __str__(self):
        return self.name


class Installation(models.Model):
    """One running copy of the POS for one customer."""

    class Deployment(models.TextChoices):
        DEDICATED = "dedicated", "Dedicated (on our VPS)"
        SHARED = "shared", "Shared cloud"
        LOCAL = "local", "Local server (customer's premises)"
        HYBRID = "hybrid", "Hybrid"

    class Plan(models.TextChoices):
        # The POS plan codes (subscriptions). Copied, not imported: the projects share nothing.
        FREE_MOBILE = "free_mobile", "Free Mobile"
        PAID_MOBILE = "paid_mobile", "Paid Mobile"
        BUSINESS = "business", "Business"
        ENTERPRISE = "enterprise", "Enterprise"

    class State(models.TextChoices):
        PLANNED = "planned", "Planned"
        ACTIVE = "active", "Active"
        SUSPENDED = "suspended", "Suspended"
        LEAVING = "leaving", "Leaving (data held)"
        REMOVED = "removed", "Removed"

    # Which states staff may move an installation to by hand. "removed" is reached only by
    # deprovisioning, which needs a second staff member (two-person rule, later step).
    MANUAL_MOVES = {
        State.PLANNED: {State.ACTIVE},
        State.ACTIVE: {State.SUSPENDED, State.LEAVING},
        State.SUSPENDED: {State.ACTIVE, State.LEAVING},
        State.LEAVING: {State.ACTIVE},
        State.REMOVED: set(),
    }

    installation_id = models.UUIDField(default=uuid.uuid4, unique=True, editable=False)
    customer = models.ForeignKey(Customer, on_delete=models.PROTECT, related_name="installations")
    slug = models.CharField(max_length=40, unique=True, validators=[SLUG])
    domain = models.CharField(max_length=253, unique=True, validators=[DOMAIN])
    deployment = models.CharField(max_length=16, choices=Deployment)
    vps = models.ForeignKey(
        Vps, on_delete=models.PROTECT, null=True, blank=True, related_name="installations"
    )
    plan = models.CharField(max_length=32, choices=Plan)
    version = models.CharField(max_length=40, validators=[VERSION])
    state = models.CharField(max_length=16, choices=State, default=State.PLANNED)
    left_at = models.DateTimeField(null=True, blank=True, editable=False)
    hold_until = models.DateField(null=True, blank=True, editable=False)
    created_at = models.DateTimeField(auto_now_add=True)
    updated_at = models.DateTimeField(auto_now=True)

    class Meta:
        ordering = ["slug"]
        constraints = [
            models.CheckConstraint(
                name="installation_vps_matches_deployment",
                condition=(
                    models.Q(deployment__in=["dedicated", "shared"], vps__isnull=False)
                    | models.Q(deployment__in=["local", "hybrid"], vps__isnull=True)
                    | models.Q(state="planned")
                ),
            )
        ]

    def __str__(self):
        return self.slug

    def save(self, *args, **kwargs):
        if self.state == self.State.LEAVING and self.left_at is None:
            self.left_at = timezone.now()
            self.hold_until = (self.left_at + timedelta(days=HOLD_DAYS)).date()
        elif self.state != self.State.LEAVING and self.state != self.State.REMOVED:
            self.left_at = self.hold_until = None
        super().save(*args, **kwargs)

    def clean(self):
        hosted = self.deployment in (self.Deployment.DEDICATED, self.Deployment.SHARED)
        if hosted and self.vps is None and self.state != self.State.PLANNED:
            raise ValidationError({"vps": "A hosted installation needs a VPS."})
        if not hosted and self.vps is not None:
            raise ValidationError({"vps": "Only hosted installations run on our VPSes."})
        if self.vps is not None and self.vps.state != Vps.State.READY:
            previous = type(self).objects.filter(pk=self.pk).values_list("vps", flat=True)
            if self.pk is None or list(previous) != [self.vps.pk]:
                raise ValidationError({"vps": f"{self.vps} is not taking new customers."})
        if self.pk is not None:
            before = type(self).objects.filter(pk=self.pk).values_list("state", flat=True).get()
            if before != self.state and self.state not in self.MANUAL_MOVES[before]:
                raise ValidationError({"state": f"Can't go from {before} to {self.state} here."})


class SupportNote(models.Model):
    """A note about a customer. Notes are added, never edited or deleted."""

    customer = models.ForeignKey(Customer, on_delete=models.PROTECT, related_name="notes")
    installation = models.ForeignKey(
        Installation, on_delete=models.PROTECT, null=True, blank=True, related_name="notes"
    )
    author = models.CharField(max_length=150, editable=False)
    body = models.TextField()
    created_at = models.DateTimeField(auto_now_add=True)

    class Meta:
        ordering = ["-created_at"]

    def __str__(self):
        return f"Note on {self.customer} by {self.author}"

    def save(self, *args, **kwargs):
        if self.pk is not None:
            raise AppendOnlyError("Support notes can't be changed.")
        super().save(*args, **kwargs)

    def clean(self):
        if self.installation_id and self.installation.customer_id != self.customer_id:
            raise ValidationError({"installation": "That installation is another customer's."})

    def delete(self, *args, **kwargs):
        raise AppendOnlyError("Support notes can't be deleted.")
