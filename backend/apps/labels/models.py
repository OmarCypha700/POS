"""Price labels and barcode stickers (step 7.1, doc 22 §5.2–5.3, doc 05 §10, ADR-053).

- A template's layout is versioned: a change makes a new version, and every print job keeps
  the version it used, so an old job reprints exactly as it was.
- A print job records, for each line, the price version printed and the words and barcode
  on the label. Jobs are never changed.
- A shelf label is out of date when the latest print of a product for a branch shows a price
  version that is no longer current, until it is reprinted or marked as done.
"""

from django.db import models
from django.db.models.functions import Lower

from apps.platform_core.models import (
    AppendOnlyModel,
    AppendOnlyQuerySet,
    AppendOnlyTenantManager,
    MoneyField,
    TenantOwnedModel,
)


class LabelTemplate(TenantOwnedModel):
    class Kind(models.TextChoices):
        SHEET = "sheet", "A4 sheet"
        ROLL = "roll", "Label printer"

    name = models.CharField(max_length=80)
    kind = models.CharField(max_length=10, choices=Kind.choices)
    is_active = models.BooleanField(default=True)
    # Which starter template it is (blank for the business's own).
    starter_code = models.CharField(max_length=40, blank=True)
    current_version = models.ForeignKey(
        "LabelTemplateVersion", on_delete=models.PROTECT, null=True, blank=True, related_name="+"
    )

    class Meta:
        constraints = [
            models.UniqueConstraint("tenant", Lower("name"), name="label_template_unique_name")
        ]

    def __str__(self):
        return self.name


class LabelTemplateVersion(AppendOnlyModel, TenantOwnedModel):
    template = models.ForeignKey(LabelTemplate, on_delete=models.PROTECT, related_name="versions")
    number = models.PositiveIntegerField()
    layout = models.JSONField()
    # None for the starter templates the system made.
    created_by = models.ForeignKey(
        "accounts.Membership", on_delete=models.PROTECT, null=True, blank=True, related_name="+"
    )

    objects = AppendOnlyTenantManager()
    all_tenants = models.Manager.from_queryset(AppendOnlyQuerySet)()

    class Meta:
        base_manager_name = "all_tenants"
        constraints = [
            models.UniqueConstraint(
                fields=["template", "number"], name="label_template_version_unique"
            )
        ]


class LabelPrintJob(AppendOnlyModel, TenantOwnedModel):
    number = models.PositiveIntegerField()  # "print job N", per business
    template_version = models.ForeignKey(
        LabelTemplateVersion, on_delete=models.PROTECT, related_name="+"
    )
    branch = models.ForeignKey("organisations.Branch", on_delete=models.PROTECT, related_name="+")
    start_position = models.PositiveSmallIntegerField(default=1)  # on a half-used sheet
    label_count = models.PositiveIntegerField()
    currency = models.CharField(max_length=3)
    printed_by = models.ForeignKey(
        "accounts.Membership", on_delete=models.PROTECT, related_name="+"
    )

    objects = AppendOnlyTenantManager()
    all_tenants = models.Manager.from_queryset(AppendOnlyQuerySet)()

    class Meta:
        base_manager_name = "all_tenants"
        constraints = [
            models.UniqueConstraint(fields=["tenant", "number"], name="label_job_unique_number")
        ]

    @property
    def policy_branch_id(self):
        return self.branch_id


class LabelPrintLine(AppendOnlyModel, TenantOwnedModel):
    """One product on a print job, with what its labels said."""

    job = models.ForeignKey(LabelPrintJob, on_delete=models.PROTECT, related_name="lines")
    position = models.PositiveIntegerField()
    variant = models.ForeignKey("catalogue.Variant", on_delete=models.PROTECT, related_name="+")
    price_version = models.ForeignKey(
        "catalogue.PriceVersion", on_delete=models.PROTECT, null=True, blank=True, related_name="+"
    )
    copies = models.PositiveSmallIntegerField()
    product_name = models.CharField(max_length=200)
    variant_name = models.CharField(max_length=100, blank=True)
    unit = models.CharField(max_length=20, blank=True)
    sku = models.CharField(max_length=64, blank=True)
    price = MoneyField(null=True, blank=True)
    barcode = models.CharField(max_length=64, blank=True)
    barcode_type = models.CharField(max_length=10, blank=True)  # ean13, upca, ean8, code128, qr

    objects = AppendOnlyTenantManager()
    all_tenants = models.Manager.from_queryset(AppendOnlyQuerySet)()

    class Meta:
        base_manager_name = "all_tenants"
        indexes = [models.Index(fields=["variant", "job"])]


class LabelMarkedDone(AppendOnlyModel, TenantOwnedModel):
    """A manager said a branch's label for this price is dealt with without reprinting it
    (for example, the price was written on by hand)."""

    variant = models.ForeignKey("catalogue.Variant", on_delete=models.PROTECT, related_name="+")
    branch = models.ForeignKey("organisations.Branch", on_delete=models.PROTECT, related_name="+")
    price_version = models.ForeignKey(
        "catalogue.PriceVersion", on_delete=models.PROTECT, related_name="+"
    )
    reason = models.CharField(max_length=200, blank=True)
    marked_by = models.ForeignKey("accounts.Membership", on_delete=models.PROTECT, related_name="+")

    objects = AppendOnlyTenantManager()
    all_tenants = models.Manager.from_queryset(AppendOnlyQuerySet)()

    class Meta:
        base_manager_name = "all_tenants"
        indexes = [models.Index(fields=["variant", "branch"])]
