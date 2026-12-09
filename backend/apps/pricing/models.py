"""Payment fee schedules (step 6.6, doc 21 §5.6, doc 05 §9).

The business enters what its providers charge, with where and when it checked. We ship no
rates. A schedule is never edited once entered: to change a rate, end the old schedule and
enter a new one, so the estimates already made stay explainable. Only the end date and the
note can change.

Tax on fees waits for S11 (doc 21 §5.6), so there is no tax_on_fee flag yet.
"""

from decimal import Decimal

from django.db import models

from apps.platform_core.models import MoneyField, TenantOwnedModel


class PaymentFeeSchedule(TenantOwnedModel):
    class Method(models.TextChoices):
        CASH = "cash"
        MOMO = "momo", "Mobile money"
        CARD = "card"
        BANK_TRANSFER = "bank_transfer", "Bank transfer"

    # "" means payments recorded at the till without going through a connected provider
    # (a card machine, a merchant mobile money number); otherwise a provider code.
    provider = models.CharField(max_length=30, blank=True)
    method = models.CharField(max_length=20, choices=Method.choices)
    rate_percent = models.DecimalField(max_digits=7, decimal_places=4)  # 1.95 means 1.95 %
    fixed = MoneyField(default=Decimal(0))
    cap = MoneyField(null=True, blank=True)  # the most charged on one payment
    minimum = MoneyField(null=True, blank=True)  # the least charged on one payment
    currency = models.CharField(max_length=3)
    effective_from = models.DateField()
    effective_to = models.DateField(null=True, blank=True)  # last day it applies; open if empty
    source = models.CharField(max_length=300)  # where the business checked it
    checked_on = models.DateField()
    note = models.CharField(max_length=300, blank=True)
    created_by = models.ForeignKey(
        "accounts.Membership", on_delete=models.PROTECT, related_name="+"
    )

    class Meta:
        indexes = [models.Index(fields=["tenant", "provider", "method", "effective_from"])]

    def __str__(self):
        return f"{self.provider or 'till'} {self.method} from {self.effective_from}"

    @property
    def rate(self):
        """The rate as a fraction, for calc.py."""
        return self.rate_percent / 100

    def applies_on(self, day):
        return self.effective_from <= day and (
            self.effective_to is None or day <= self.effective_to
        )


class PriceRecommendationRun(TenantOwnedModel):
    """One run of the pricing assistant (step 6.7, doc 21 §5.7, doc 05 §9). What was asked
    and what it suggested never change; only where it stands (asked, applied…) moves on.
    Nothing is applied before a manager approves it, and never by the person who ran it."""

    class Strategy(models.TextChoices):
        KEEP_PROFIT = "keep_profit", "Keep the profit amount"
        KEEP_MARGIN = "keep_margin", "Keep the margin %"
        CHANGE_PERCENT = "change_percent", "Change by a %"

    class Status(models.TextChoices):
        READY = "ready"  # suggestions to look at
        WAITING_APPROVAL = "waiting_approval"
        APPLIED = "applied"
        DECLINED = "declined"

    number = models.PositiveIntegerField()  # "run N", per business
    strategy = models.CharField(max_length=20, choices=Strategy.choices)
    change_percent = models.DecimalField(max_digits=7, decimal_places=2, null=True, blank=True)
    target_margin_percent = models.DecimalField(
        max_digits=7, decimal_places=2, null=True, blank=True
    )  # keep_margin: empty keeps each product's own margin
    min_margin_percent = models.DecimalField(max_digits=7, decimal_places=2, null=True, blank=True)
    max_increase_percent = models.DecimalField(
        max_digits=7, decimal_places=2, null=True, blank=True
    )
    rounding = models.DecimalField(max_digits=8, decimal_places=4, default=Decimal("0.10"))
    # [{"schedule": id or None, "label", "share_percent", "fees": "1.95 % + 0.00"}]
    mix = models.JSONField(default=list)
    mix_source = models.CharField(max_length=200, blank=True)
    product_ids = models.JSONField(default=list, blank=True)
    category_ids = models.JSONField(default=list, blank=True)
    excluded_product_ids = models.JSONField(default=list, blank=True)
    all_products = models.BooleanField(default=False)
    currency = models.CharField(max_length=3)
    ran_by = models.ForeignKey("accounts.Membership", on_delete=models.PROTECT, related_name="+")
    ran_at = models.DateTimeField()
    status = models.CharField(max_length=20, choices=Status.choices, default=Status.READY)
    approval_request_id = models.UUIDField(null=True, blank=True)
    asked_by = models.ForeignKey(
        "accounts.Membership", on_delete=models.PROTECT, null=True, blank=True, related_name="+"
    )
    asked_at = models.DateTimeField(null=True, blank=True)
    reason = models.CharField(max_length=200, blank=True)  # why the prices should change
    decided_by = models.ForeignKey(
        "accounts.Membership", on_delete=models.PROTECT, null=True, blank=True, related_name="+"
    )
    decided_at = models.DateTimeField(null=True, blank=True)
    decision_note = models.CharField(max_length=200, blank=True)
    applied_count = models.PositiveIntegerField(default=0)

    class Meta:
        constraints = [
            models.UniqueConstraint(fields=["tenant", "number"], name="price_run_unique_number")
        ]

    def __str__(self):
        return f"Pricing run {self.number}"


class PriceRecommendationLine(TenantOwnedModel):
    """One variant's suggestion in a run. `selected` and the apply fields record what was
    asked for and what happened; the suggestion itself never changes."""

    class Status(models.TextChoices):
        CHANGE = "change"
        SAME = "same"
        LEFT_OUT = "left_out"

    run = models.ForeignKey(PriceRecommendationRun, on_delete=models.CASCADE, related_name="lines")
    variant = models.ForeignKey("catalogue.Variant", on_delete=models.PROTECT, related_name="+")
    product_id = models.UUIDField()
    name = models.CharField(max_length=310)
    old_price = MoneyField(null=True, blank=True)
    old_price_version_id = models.UUIDField(null=True, blank=True)
    cost = MoneyField(null=True, blank=True)
    new_price = MoneyField(null=True, blank=True)
    margin_before = models.DecimalField(max_digits=9, decimal_places=2, null=True, blank=True)
    margin_after = models.DecimalField(max_digits=9, decimal_places=2, null=True, blank=True)
    status = models.CharField(max_length=10, choices=Status.choices)
    why = models.JSONField(default=list)
    selected = models.BooleanField(default=False)
    applied_price_version_id = models.UUIDField(null=True, blank=True)
    apply_note = models.CharField(max_length=200, blank=True)

    class Meta:
        indexes = [models.Index(fields=["run", "name"])]
