"""Till shifts and cash in the drawer (step 4.1, doc 16 §3, D3).

A shift is opened on a till with a counted float and closed with a count. Everything that
moves cash at that till in between (cash sales net of change, cash debt payments, cash
expenses, and the pay-ins, payouts and drops recorded here) gives the cash expected. The
server works it out again at close, and the difference is recorded and audited, never
adjusted away. Shifts are opened and closed on the till, possibly offline; the device makes
the ids.
"""

from django.db import models

from apps.platform_core.models import (
    AppendOnlyModel,
    AppendOnlyQuerySet,
    AppendOnlyTenantManager,
    MoneyField,
    TenantOwnedModel,
)


class Shift(TenantOwnedModel):
    class Status(models.TextChoices):
        OPEN = "open"
        CLOSED = "closed"

    branch = models.ForeignKey("organisations.Branch", on_delete=models.PROTECT, related_name="+")
    register = models.ForeignKey(
        "organisations.Register", on_delete=models.PROTECT, related_name="+"
    )
    device = models.ForeignKey("accounts.Device", on_delete=models.PROTECT, related_name="+")
    currency = models.CharField(max_length=3)
    status = models.CharField(max_length=10, choices=Status.choices, default=Status.OPEN)

    opened_by = models.ForeignKey("accounts.Membership", on_delete=models.PROTECT, related_name="+")
    opening_float = MoneyField()
    opened_at = models.DateTimeField()  # device time, informational
    open_recorded_at = models.DateTimeField()

    closed_by = models.ForeignKey(
        "accounts.Membership", on_delete=models.PROTECT, null=True, blank=True, related_name="+"
    )
    closed_at = models.DateTimeField(null=True, blank=True)  # device time
    close_recorded_at = models.DateTimeField(null=True, blank=True)
    counted_cash = MoneyField(null=True, blank=True)
    expected_cash = MoneyField(null=True, blank=True)  # worked out by the server at close
    client_expected_cash = MoneyField(null=True, blank=True)  # what the till showed
    difference = MoneyField(null=True, blank=True)  # counted - expected; + over, - short
    breakdown = models.JSONField(default=dict, blank=True)  # the server's figures at close
    close_note = models.CharField(max_length=200, blank=True)

    class Meta:
        indexes = [
            models.Index(fields=["tenant", "register", "opened_at"]),
            models.Index(fields=["tenant", "branch", "opened_at"]),
            models.Index(fields=["tenant", "status"]),
        ]

    @property
    def policy_branch_id(self):
        return self.branch_id

    @property
    def policy_register_id(self):
        return self.register_id

    def __str__(self):
        return f"shift {self.id} ({self.status})"


class CashMovement(AppendOnlyModel, TenantOwnedModel):
    """Cash put into or taken out of the drawer for something other than a sale, a debt
    payment or an expense. Never edited (ADR-032)."""

    class Kind(models.TextChoices):
        PAY_IN = "pay_in"  # e.g. change brought from the bank
        PAYOUT = "payout"  # e.g. paid a porter from the drawer
        DROP = "drop"  # taken to the safe or the owner during the shift

    shift = models.ForeignKey(Shift, on_delete=models.PROTECT, related_name="movements")
    kind = models.CharField(max_length=10, choices=Kind.choices)
    amount = MoneyField()  # always > 0; the kind gives the direction
    currency = models.CharField(max_length=3)
    reason = models.CharField(max_length=200, blank=True)
    membership = models.ForeignKey(
        "accounts.Membership", on_delete=models.PROTECT, related_name="+"
    )
    device = models.ForeignKey("accounts.Device", on_delete=models.PROTECT, related_name="+")
    occurred_at = models.DateTimeField()  # device time
    recorded_at = models.DateTimeField()

    objects = AppendOnlyTenantManager()
    all_tenants = models.Manager.from_queryset(AppendOnlyQuerySet)()

    class Meta:
        base_manager_name = "all_tenants"
        indexes = [models.Index(fields=["tenant", "shift", "occurred_at"])]


class DrawerOpening(AppendOnlyModel, TenantOwnedModel):
    """The cash drawer opened by a till (step 7.5, doc 22 §5.7): who, which till, which shift
    and why. A no-sale opening is a known theft path, so every opening is kept, never edited
    (ADR-032), and in the audit log. Recorded on the till, possibly offline."""

    class Reason(models.TextChoices):
        CASH_SALE = "cash_sale"  # opened with the receipt of a sale paid (partly) in cash
        NO_SALE = "no_sale"  # "Open drawer" without a sale

    branch = models.ForeignKey("organisations.Branch", on_delete=models.PROTECT, related_name="+")
    register = models.ForeignKey(
        "organisations.Register", on_delete=models.PROTECT, related_name="+"
    )
    shift = models.ForeignKey(
        Shift, on_delete=models.PROTECT, null=True, blank=True, related_name="drawer_openings"
    )
    reason = models.CharField(max_length=10, choices=Reason.choices)
    sale_id = models.UUIDField(null=True, blank=True)  # the sale, for a cash-sale opening
    note = models.CharField(max_length=200, blank=True)
    membership = models.ForeignKey(
        "accounts.Membership", on_delete=models.PROTECT, related_name="+"
    )
    device = models.ForeignKey("accounts.Device", on_delete=models.PROTECT, related_name="+")
    occurred_at = models.DateTimeField()  # device time
    recorded_at = models.DateTimeField()

    objects = AppendOnlyTenantManager()
    all_tenants = models.Manager.from_queryset(AppendOnlyQuerySet)()

    class Meta:
        base_manager_name = "all_tenants"
        indexes = [models.Index(fields=["tenant", "register", "occurred_at"])]

    @property
    def policy_branch_id(self):
        return self.branch_id

    @property
    def policy_register_id(self):
        return self.register_id
