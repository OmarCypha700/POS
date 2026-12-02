"""Sales recorded from devices (doc 05 §3.5, doc 11 §4.1).

A completed sale is a fact: it is never edited or deleted. Corrections (voids, returns) arrive
in later phases as separate linked records. Ids come from the device, so the same sale keeps
the same id everywhere (ADR-010).
"""

from django.db import models

from apps.platform_core.models import MoneyField, TenantOwnedModel

QUANTITY = {"max_digits": 14, "decimal_places": 3}


class Sale(TenantOwnedModel):
    class Status(models.TextChoices):
        COMPLETED = "completed"

    branch = models.ForeignKey("organisations.Branch", on_delete=models.PROTECT, related_name="+")
    register = models.ForeignKey(
        "organisations.Register", on_delete=models.PROTECT, related_name="+"
    )
    device = models.ForeignKey("accounts.Device", on_delete=models.PROTECT, related_name="+")
    membership = models.ForeignKey(
        "accounts.Membership", on_delete=models.PROTECT, related_name="+"
    )
    receipt_no = models.CharField(max_length=60)
    device_seq = models.PositiveBigIntegerField()
    status = models.CharField(max_length=20, choices=Status.choices, default=Status.COMPLETED)
    currency = models.CharField(max_length=3)
    subtotal = MoneyField()
    total = MoneyField()
    tendered_total = MoneyField()
    change_total = MoneyField()
    client_totals = models.JSONField(default=dict)  # as sent by the device, for comparison
    device_created_at = models.DateTimeField()  # informational: device clocks are not trusted
    server_received_at = models.DateTimeField()
    inbox_event_id = models.UUIDField(null=True, blank=True)
    customer_id = models.UUIDField(null=True, blank=True)  # customers.Customer (step 3.3)
    fiscal_no = models.CharField(max_length=60, blank=True)  # reserved for GRA E-VAT (S11)
    fiscal_status = models.CharField(max_length=20, default="not_applicable")

    class Meta:
        constraints = [
            models.UniqueConstraint(fields=["device", "device_seq"], name="sale_unique_device_seq")
        ]
        indexes = [
            models.Index(fields=["tenant", "branch", "device_created_at"]),
            models.Index(fields=["tenant", "register", "device_created_at"]),
        ]

    @property
    def policy_branch_id(self):
        return self.branch_id

    @property
    def policy_register_id(self):
        return self.register_id

    def __str__(self):
        return self.receipt_no


class SaleLine(TenantOwnedModel):
    sale = models.ForeignKey(Sale, on_delete=models.PROTECT, related_name="lines")
    line_no = models.PositiveIntegerField()
    variant = models.ForeignKey("catalogue.Variant", on_delete=models.PROTECT, related_name="+")
    product_name = models.CharField(max_length=200)  # snapshot at time of sale
    quantity = models.DecimalField(**QUANTITY)
    unit_price = MoneyField()
    price_version = models.ForeignKey(
        "catalogue.PriceVersion", on_delete=models.PROTECT, null=True, blank=True, related_name="+"
    )
    line_total = MoneyField()

    class Meta:
        constraints = [
            models.UniqueConstraint(fields=["sale", "line_no"], name="sale_line_unique_no")
        ]


class SaleTender(TenantOwnedModel):
    """One way the customer paid. Cash is counted in the drawer. MoMo, card and bank
    transfer are RECORDED, not verified (step 3.1, PRD §7.7): the cashier confirmed the
    payment outside the app. Gateway-verified payments arrive in Phase 6."""

    class Method(models.TextChoices):
        CASH = "cash"
        MOMO = "momo", "Mobile money"
        CARD = "card"
        BANK_TRANSFER = "bank_transfer", "Bank transfer"
        CREDIT = "credit", "On credit"  # owed by the sale's customer (step 3.3)

    class Verification(models.TextChoices):
        NOT_REQUIRED = "not_required"  # cash
        RECORDED = "recorded"  # entered by the cashier; nobody checked it with a provider
        NOT_APPLICABLE = "not_applicable"  # credit: no money changed hands

    sale = models.ForeignKey(Sale, on_delete=models.PROTECT, related_name="tenders")
    method = models.CharField(max_length=20, choices=Method.choices)
    amount = MoneyField()  # amount handed over
    change = MoneyField()
    reference = models.CharField(max_length=100, blank=True)  # e.g. MoMo transaction id
    verification = models.CharField(
        max_length=20, choices=Verification.choices, default=Verification.NOT_REQUIRED
    )
