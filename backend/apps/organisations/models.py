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

    class BusinessType(models.TextChoices):
        SHOP = "shop", "Shop or mini-mart"
        SUPERMARKET = "supermarket", "Supermarket"
        WHOLESALE = "wholesale", "Wholesale"
        PHARMACY = "pharmacy", "Pharmacy or chemical shop"
        TAKEAWAY = "takeaway", "Food takeaway"
        SERVICES = "services", "Salon or services"
        OTHER = "other", "Other"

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
    # Does a cash sale need an open shift? On by default: a cash sale outside any shift is in
    # no drawer count, so a shortage cannot be caught. Only matters while shifts are on.
    require_shift_for_cash = models.BooleanField(default=True, db_default=True)
    # Step 29.3 (doc 29, ADR-064): the shop's logo as a small image data address, drawn on the
    # customer screen and receipts. Validated in display.py; empty = no logo.
    display_logo = models.TextField(blank=True, default="", db_default="")
    currency = models.CharField(max_length=3, default="GHS")
    locale = models.CharField(max_length=20, default="en-GH")
    timezone = models.CharField(max_length=50, default="Africa/Accra")
    rounding_rule = models.CharField(
        max_length=10, choices=Rounding.choices, default=Rounding.HALF_UP
    )
    # Step 5.5 (D-P7): permission codes that make someone "must use two-step sign-in".
    # Empty = nobody is required to (the default).
    two_step_for = models.JSONField(default=list, blank=True)

    # Step M.0 (doc 27, ADR-062): what kind of business this is, and which modules the owner
    # turned on or off, as {module key: bool}. A missing key is the module's default
    # (organisations/modules.py). Both have database defaults, so an older release can still
    # add a business after a rollback.
    business_type = models.CharField(
        max_length=20, choices=BusinessType.choices, blank=True, default="", db_default=""
    )
    modules = models.JSONField(blank=True, default=dict, db_default={})

    # Doc 30: a batch within this many days of its expiry date counts as expiring soon.
    expiring_soon_days = models.PositiveSmallIntegerField(default=90, db_default=90)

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


class DisplaySlide(TenantOwnedModel):
    """A promotion on the customer screen's idle screen (doc 29 §4.5): a picture, or a
    headline with a line of text, shown between optional dates. A poster, never a discount."""

    class Kind(models.TextChoices):
        IMAGE = "image", "Picture"
        TEXT = "text", "Headline and text"

    kind = models.CharField(max_length=10, choices=Kind.choices)
    headline = models.CharField(max_length=120, blank=True, default="")
    body = models.CharField(max_length=200, blank=True, default="")
    image = models.TextField(blank=True, default="")  # an image data address (display.py)
    starts_on = models.DateField(null=True, blank=True)
    ends_on = models.DateField(null=True, blank=True)
    position = models.PositiveIntegerField(default=0)
    is_active = models.BooleanField(default=True)

    class Meta:
        ordering = ["position", "created_at"]

    def __str__(self):
        return self.headline or f"{self.kind} slide"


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
