"""Expenses: money the business paid out (step 3.4, doc 13 §3, D9).

An expense is recorded on a device, possibly offline, and is never edited or deleted
(ADR-032); corrections come with Phase 4. Cash expenses reduce the cash expected in the
drawer in the daily summary (3.5).
"""

from django.db import models
from django.db.models.functions import Lower

from apps.platform_core.models import (
    AppendOnlyModel,
    AppendOnlyQuerySet,
    AppendOnlyTenantManager,
    MoneyField,
    TenantOwnedModel,
    VersionedModel,
)


class ExpenseCategory(VersionedModel, TenantOwnedModel):
    """What the money went on (transport, rent...). Archived rather than deleted, so old
    expenses keep their category and devices learn about it through pull."""

    name = models.CharField(max_length=60)
    sort_order = models.PositiveIntegerField(default=0)
    is_active = models.BooleanField(default=True)

    class Meta:
        constraints = [
            models.UniqueConstraint("tenant", Lower("name"), name="expense_category_unique_name")
        ]
        verbose_name_plural = "expense categories"

    def __str__(self):
        return self.name


class Expense(AppendOnlyModel, TenantOwnedModel):
    """The id comes from the device that recorded it."""

    class Verification(models.TextChoices):
        NOT_REQUIRED = "not_required"  # cash
        RECORDED = "recorded"  # MoMo/card/bank: entered by staff, not verified

    category = models.ForeignKey(
        ExpenseCategory, on_delete=models.PROTECT, null=True, blank=True, related_name="+"
    )
    amount = MoneyField()  # always > 0
    currency = models.CharField(max_length=3)
    method = models.CharField(max_length=20)  # cash, momo, card, bank_transfer
    reference = models.CharField(max_length=100, blank=True)
    verification = models.CharField(max_length=20, choices=Verification.choices)
    note = models.CharField(max_length=200, blank=True)
    branch = models.ForeignKey(
        "organisations.Branch", on_delete=models.PROTECT, null=True, blank=True, related_name="+"
    )  # null: recorded on a device that is not a till (business-wide expense)
    register = models.ForeignKey(
        "organisations.Register", on_delete=models.PROTECT, null=True, blank=True, related_name="+"
    )
    device = models.ForeignKey(
        "accounts.Device", on_delete=models.PROTECT, null=True, blank=True, related_name="+"
    )
    membership = models.ForeignKey(
        "accounts.Membership", on_delete=models.PROTECT, related_name="+"
    )  # who recorded it
    shift_id = models.UUIDField(null=True, blank=True)  # paid from this till shift (4.1)
    occurred_at = models.DateTimeField()  # device time, informational
    recorded_at = models.DateTimeField()

    objects = AppendOnlyTenantManager()
    all_tenants = models.Manager.from_queryset(AppendOnlyQuerySet)()

    class Meta:
        base_manager_name = "all_tenants"
        indexes = [
            models.Index(fields=["tenant", "occurred_at"]),
            models.Index(fields=["tenant", "branch", "occurred_at"]),
        ]
