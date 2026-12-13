"""Tenancy structure (doc 05 §3.1, Spec §5).

A tenant is the isolation boundary. A branch is not a tenant; a register is not a branch.
"""

from django.db import models

from apps.platform_core.models import TenantOwnedModel, TimestampedModel, UUIDModel


class Tenant(UUIDModel, TimestampedModel):
    class Status(models.TextChoices):
        ACTIVE = "active"
        SUSPENDED = "suspended"
        WRITE_FROZEN = "write_frozen"  # migration cutover (doc 06 §11.2)
        ARCHIVED = "archived"

    name = models.CharField(max_length=200)
    status = models.CharField(max_length=20, choices=Status.choices, default=Status.ACTIVE)
    deployment_mode = models.CharField(max_length=20)
    # Step 9.4: where a moved business now lives, told to its tills at the server it left.
    # Never exported: the new server is the home, and must not send anyone elsewhere.
    moved_to = models.CharField(max_length=200, blank=True, db_default="")
    moved_at = models.DateTimeField(null=True, blank=True)
    # Step 9.5: when what the tills sent was last taken off this server. The old copy isn't
    # removed while something arrived later.
    held_exported_at = models.DateTimeField(null=True, blank=True)

    def __str__(self):
        return self.name


class Organisation(TenantOwnedModel):
    class Rounding(models.TextChoices):
        HALF_UP = "HALF_UP"
        HALF_EVEN = "HALF_EVEN"

    legal_name = models.CharField(max_length=200)
    trading_name = models.CharField(max_length=200, blank=True)
    tin = models.CharField("Taxpayer identification number", max_length=50, blank=True)
    vat_registered = models.BooleanField(default=False)
    # Shown on receipts (step 3.6). The address printed is the branch's.
    phone = models.CharField(max_length=30, blank=True)
    receipt_footer = models.CharField(max_length=120, blank=True)
    # Till shifts with a counted float and cash-up (step 4.1, doc 16 D3). None = the plan's
    # default (entitlement "defaults.shifts_on"); True/False = the owner's choice.
    use_shifts = models.BooleanField(null=True, blank=True)
    currency = models.CharField(max_length=3, default="GHS")
    locale = models.CharField(max_length=20, default="en-GH")
    timezone = models.CharField(max_length=50, default="Africa/Accra")
    rounding_rule = models.CharField(
        max_length=10, choices=Rounding.choices, default=Rounding.HALF_UP
    )
    # Step 5.5 (D-P7): permission codes that make someone "must use two-step sign-in".
    # Empty = nobody is required to (the default).
    two_step_for = models.JSONField(default=list, blank=True)

    def __str__(self):
        return self.trading_name or self.legal_name


class Branch(TenantOwnedModel):
    organisation = models.ForeignKey(Organisation, on_delete=models.PROTECT, related_name="+")
    code = models.CharField(max_length=20)
    name = models.CharField(max_length=200)
    address = models.TextField(blank=True)
    timezone = models.CharField(max_length=50, blank=True)  # blank = organisation timezone
    is_active = models.BooleanField(default=True)

    class Meta:
        constraints = [
            models.UniqueConstraint(fields=["tenant", "code"], name="branch_unique_code")
        ]

    @property
    def policy_branch_id(self):
        return self.id

    def __str__(self):
        return self.name


class Outlet(TenantOwnedModel):
    """Optional sub-location or department within a branch."""

    branch = models.ForeignKey(Branch, on_delete=models.PROTECT, related_name="+")
    name = models.CharField(max_length=200)
    is_active = models.BooleanField(default=True)

    @property
    def policy_branch_id(self):
        return self.branch_id


class Register(TenantOwnedModel):
    """A checkout station. Receipt prefixes derive from branch code + register code."""

    class ReceiptPaper(models.TextChoices):
        # Step 7.3 (doc 22 §5.5): the width of the till's receipt printer paper.
        MM80 = "80mm", "80 mm"
        MM58 = "58mm", "58 mm"

    branch = models.ForeignKey(Branch, on_delete=models.PROTECT, related_name="+")
    outlet = models.ForeignKey(
        Outlet, on_delete=models.PROTECT, null=True, blank=True, related_name="+"
    )
    code = models.CharField(max_length=20)
    name = models.CharField(max_length=200)
    is_active = models.BooleanField(default=True)
    receipt_paper = models.CharField(
        max_length=10, choices=ReceiptPaper.choices, default=ReceiptPaper.MM80
    )

    class Meta:
        constraints = [
            models.UniqueConstraint(fields=["branch", "code"], name="register_unique_code")
        ]

    @property
    def policy_branch_id(self):
        return self.branch_id

    @property
    def policy_register_id(self):
        return self.id

    def __str__(self):
        return self.name
