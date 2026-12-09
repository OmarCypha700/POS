"""Customers and what they owe (step 3.3, doc 13 §4.2-4.3).

A customer's balance is the sum of their ledger. The ledger is append-only (ADR-032): a
credit sale adds what the customer owes, a payment takes it off. `Customer.balance` is a
projection kept in the same transaction as each ledger entry so tills can pull it; it must
always equal the ledger sum (tested). A negative balance means the shop holds money for the
customer (they paid more than they owed).
"""

from django.db import models
from django.db.models import Q

from apps.platform_core.models import (
    AppendOnlyModel,
    AppendOnlyQuerySet,
    AppendOnlyTenantManager,
    MoneyField,
    TenantOwnedModel,
    VersionedModel,
)


class Customer(VersionedModel, TenantOwnedModel):
    """Ids come from the device that created the customer (possibly offline)."""

    name = models.CharField(max_length=120)
    # Digits only (a leading + kept), NULL when absent; not unique: duplicates are flagged.
    phone = models.CharField(max_length=30, null=True, blank=True)  # noqa: DJ001
    credit_limit = MoneyField(null=True, blank=True)  # warning only, never blocks (D4)
    is_active = models.BooleanField(default=True)
    balance = MoneyField(default=0)  # projection of the ledger; positive = customer owes
    # Bumped only when name/phone/limit/active change, so an edit made from a stale copy can
    # be told apart from balance updates (which also bump server_version).
    details_version = models.PositiveIntegerField(default=1)
    created_on_device = models.ForeignKey(
        "accounts.Device", on_delete=models.PROTECT, null=True, blank=True, related_name="+"
    )
    created_by_membership_id = models.UUIDField(null=True, blank=True)

    class Meta:
        indexes = [
            models.Index(fields=["tenant", "name"]),
            models.Index(fields=["tenant", "phone"]),
        ]

    def __str__(self):
        return self.name


class CustomerLedgerEntry(AppendOnlyModel, TenantOwnedModel):
    class Kind(models.TextChoices):
        CREDIT_SALE = "credit_sale"  # amount > 0: the customer owes more
        PAYMENT = "payment"  # amount < 0: the customer paid
        REFUND = "refund"  # amount < 0: items returned from a credit sale (step 4.4)

    class Verification(models.TextChoices):
        NOT_APPLICABLE = "not_applicable"  # credit sales
        NOT_REQUIRED = "not_required"  # cash payments
        RECORDED = "recorded"  # MoMo/card/bank: entered by the cashier, not verified

    customer = models.ForeignKey(Customer, on_delete=models.PROTECT, related_name="ledger")
    seq = models.PositiveBigIntegerField(db_index=True, editable=False)  # strict order
    kind = models.CharField(max_length=20, choices=Kind.choices)
    amount = MoneyField()  # signed
    balance_after = MoneyField()
    currency = models.CharField(max_length=3)
    sale_id = models.UUIDField(null=True, blank=True)
    payment_id = models.UUIDField(null=True, blank=True)  # device-made id of the payment
    shift_id = models.UUIDField(null=True, blank=True)  # till shift of a payment (step 4.1)
    receipt_no = models.CharField(max_length=60, blank=True)
    method = models.CharField(max_length=20, blank=True)
    reference = models.CharField(max_length=100, blank=True)
    verification = models.CharField(
        max_length=20, choices=Verification.choices, default=Verification.NOT_APPLICABLE
    )
    branch = models.ForeignKey(
        "organisations.Branch", on_delete=models.PROTECT, null=True, blank=True, related_name="+"
    )
    register = models.ForeignKey(
        "organisations.Register", on_delete=models.PROTECT, null=True, blank=True, related_name="+"
    )
    device = models.ForeignKey(
        "accounts.Device", on_delete=models.PROTECT, null=True, blank=True, related_name="+"
    )
    membership = models.ForeignKey(
        "accounts.Membership", on_delete=models.PROTECT, related_name="+"
    )  # who took the sale or payment
    occurred_at = models.DateTimeField()  # device time, informational
    recorded_at = models.DateTimeField()

    objects = AppendOnlyTenantManager()
    all_tenants = models.Manager.from_queryset(AppendOnlyQuerySet)()

    class Meta:
        base_manager_name = "all_tenants"
        constraints = [
            models.UniqueConstraint(
                fields=["tenant", "payment_id"],
                condition=Q(payment_id__isnull=False),
                name="customer_ledger_unique_payment",
            )
        ]
        indexes = [models.Index(fields=["customer", "seq"])]
