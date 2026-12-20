"""Stock ledger and per-branch stock levels (ADR-032, doc 06 §7).

StockMovement is the record of truth and is never changed. StockLevel is a projection kept in
step in the same transaction; it can always be rebuilt from the ledger.
"""

from django.db import models

from apps.platform_core.models import (
    AppendOnlyModel,
    AppendOnlyQuerySet,
    AppendOnlyTenantManager,
    MoneyField,
    TenantOwnedModel,
    VersionedModel,
)

QUANTITY = {"max_digits": 14, "decimal_places": 3}


class Batch(VersionedModel, TenantOwnedModel):
    """One batch of a product: the maker's number and when it expires (doc 30). Only
    products with `track_batches` have them."""

    variant = models.ForeignKey("catalogue.Variant", on_delete=models.PROTECT, related_name="+")
    number = models.CharField(max_length=60)
    expiry_date = models.DateField()  # usable through this day

    class Meta:
        constraints = [
            models.UniqueConstraint(
                fields=["tenant", "variant", "number"], name="batch_number_unique"
            )
        ]


class BatchLevel(VersionedModel, TenantOwnedModel):
    """How much of a batch a branch holds. StockLevel stays the total: what it holds beyond
    its batches is stock "with no batch", worked out and never stored."""

    batch = models.ForeignKey(Batch, on_delete=models.PROTECT, related_name="levels")
    branch = models.ForeignKey("organisations.Branch", on_delete=models.PROTECT, related_name="+")
    on_hand = models.DecimalField(default=0, **QUANTITY)

    class Meta:
        constraints = [
            models.UniqueConstraint(fields=["batch", "branch"], name="batch_level_unique")
        ]

    @property
    def policy_branch_id(self):
        return self.branch_id


class StockMovement(AppendOnlyModel, TenantOwnedModel):
    """Ordered by `seq` (from the global change counter), never by timestamp: several
    movements can share a timestamp, and a ledger's running balance needs a strict order."""

    class Reason(models.TextChoices):
        OPENING = "opening"
        SALE = "sale"
        ADJUSTMENT = "adjustment"
        RETURN = "return"  # a customer brought it back (step 4.4)
        WRITE_OFF = "write_off"  # came back but cannot be sold again (step 4.4)
        # Step 4.6: why stock was adjusted by hand. "adjustment" stays for older records.
        DAMAGED = "damaged"
        EXPIRED = "expired"
        THEFT = "theft"  # theft or loss
        FOUND = "found"
        CORRECTION = "correction"
        TRANSFER_OUT = "transfer_out"  # sent to another branch
        TRANSFER_IN = "transfer_in"  # received from another branch, or a cancelled transfer
        STOCKTAKE = "stocktake"  # a counted difference, applied
        RECEIPT = "receipt"  # goods received from a supplier (step 4.7)
        BATCH_ASSIGNED = "batch_assigned"  # counted into a batch; the total is unchanged

    variant = models.ForeignKey("catalogue.Variant", on_delete=models.PROTECT, related_name="+")
    branch = models.ForeignKey("organisations.Branch", on_delete=models.PROTECT, related_name="+")
    qty_delta = models.DecimalField(**QUANTITY)
    reason = models.CharField(max_length=20, choices=Reason.choices)
    batch = models.ForeignKey(
        Batch, on_delete=models.PROTECT, null=True, blank=True, related_name="+"
    )
    source_type = models.CharField(max_length=50, blank=True)  # e.g. "sale"
    source_id = models.UUIDField(null=True, blank=True)
    unit_cost = MoneyField(null=True, blank=True)
    note = models.CharField(max_length=300, blank=True)
    actor_membership_id = models.UUIDField(null=True, blank=True)
    occurred_at = models.DateTimeField()
    balance_after = models.DecimalField(**QUANTITY)
    seq = models.PositiveBigIntegerField(db_index=True, editable=False)

    objects = AppendOnlyTenantManager()
    all_tenants = models.Manager.from_queryset(AppendOnlyQuerySet)()

    class Meta:
        base_manager_name = "all_tenants"
        indexes = [
            models.Index(fields=["tenant", "variant", "branch", "occurred_at"]),
            models.Index(fields=["tenant", "source_type", "source_id"]),
        ]

    @property
    def policy_branch_id(self):
        return self.branch_id


class StockLevel(VersionedModel, TenantOwnedModel):
    variant = models.ForeignKey("catalogue.Variant", on_delete=models.PROTECT, related_name="+")
    branch = models.ForeignKey("organisations.Branch", on_delete=models.PROTECT, related_name="+")
    on_hand = models.DecimalField(default=0, **QUANTITY)

    class Meta:
        constraints = [
            models.UniqueConstraint(fields=["variant", "branch"], name="stock_level_unique")
        ]

    @property
    def policy_branch_id(self):
        return self.branch_id


class StockTransfer(TenantOwnedModel):
    """Stock sent from one branch to another (step 4.6, doc 16 §4.3). Sending takes it out of
    the sending branch; receiving puts what arrived into the receiving branch. Between the
    two it is in transit. What did not arrive is recorded as a shortfall, never hidden."""

    class Status(models.TextChoices):
        SENT = "sent"  # in transit
        RECEIVED = "received"
        CANCELLED = "cancelled"  # sent back to the sending branch before it was received

    number = models.CharField(max_length=20)  # TR-000001, per business
    from_branch = models.ForeignKey(
        "organisations.Branch", on_delete=models.PROTECT, related_name="+"
    )
    to_branch = models.ForeignKey(
        "organisations.Branch", on_delete=models.PROTECT, related_name="+"
    )
    status = models.CharField(max_length=10, choices=Status.choices, default=Status.SENT)
    note = models.CharField(max_length=300, blank=True)
    sent_by = models.ForeignKey("accounts.Membership", on_delete=models.PROTECT, related_name="+")
    sent_at = models.DateTimeField()
    received_by = models.ForeignKey(
        "accounts.Membership", on_delete=models.PROTECT, null=True, blank=True, related_name="+"
    )
    received_at = models.DateTimeField(null=True, blank=True)
    receive_note = models.CharField(max_length=300, blank=True)

    class Meta:
        constraints = [
            models.UniqueConstraint(fields=["tenant", "number"], name="stock_transfer_number")
        ]
        indexes = [models.Index(fields=["tenant", "status", "sent_at"])]

    @property
    def policy_branch_id(self):
        return self.from_branch_id

    def __str__(self):
        return f"transfer {self.number}"


class StockTransferLine(TenantOwnedModel):
    transfer = models.ForeignKey(StockTransfer, on_delete=models.PROTECT, related_name="lines")
    variant = models.ForeignKey("catalogue.Variant", on_delete=models.PROTECT, related_name="+")
    batch = models.ForeignKey(  # doc 30: null when not in a batch
        Batch, on_delete=models.PROTECT, null=True, blank=True, related_name="+"
    )
    quantity_sent = models.DecimalField(**QUANTITY)
    quantity_received = models.DecimalField(null=True, blank=True, **QUANTITY)
    unit_cost = MoneyField(null=True, blank=True)  # the product's cost when sent


class Stocktake(TenantOwnedModel):
    """A count of a branch's stock (step 4.6). Each counted line remembers what the records
    said when it was counted, so sales made during the count are not counted twice. Applying
    posts the differences as stocktake movements. Big differences (D12) need approval."""

    class Status(models.TextChoices):
        COUNTING = "counting"
        WAITING_APPROVAL = "waiting_approval"
        APPLIED = "applied"
        CANCELLED = "cancelled"

    number = models.CharField(max_length=20)  # ST-000001, per business
    branch = models.ForeignKey("organisations.Branch", on_delete=models.PROTECT, related_name="+")
    status = models.CharField(max_length=20, choices=Status.choices, default=Status.COUNTING)
    note = models.CharField(max_length=300, blank=True)
    started_by = models.ForeignKey(
        "accounts.Membership", on_delete=models.PROTECT, related_name="+"
    )
    submitted_by = models.ForeignKey(
        "accounts.Membership", on_delete=models.PROTECT, null=True, blank=True, related_name="+"
    )
    submitted_at = models.DateTimeField(null=True, blank=True)
    applied_at = models.DateTimeField(null=True, blank=True)
    approval_request_id = models.UUIDField(null=True, blank=True)
    # Worked out when submitted, kept as shown to the approver.
    difference_value = MoneyField(null=True, blank=True)  # sum of |difference| x cost
    lines_counted = models.PositiveIntegerField(default=0)
    lines_different = models.PositiveIntegerField(default=0)

    class Meta:
        constraints = [
            models.UniqueConstraint(fields=["tenant", "number"], name="stocktake_number")
        ]
        indexes = [models.Index(fields=["tenant", "branch", "status"])]

    @property
    def policy_branch_id(self):
        return self.branch_id

    def __str__(self):
        return f"stocktake {self.number}"


class StocktakeLine(TenantOwnedModel):
    stocktake = models.ForeignKey(Stocktake, on_delete=models.PROTECT, related_name="lines")
    variant = models.ForeignKey("catalogue.Variant", on_delete=models.PROTECT, related_name="+")
    batch = models.ForeignKey(  # doc 30: a batched product has a row per batch and one without
        Batch, on_delete=models.PROTECT, null=True, blank=True, related_name="+"
    )
    counted = models.DecimalField(null=True, blank=True, **QUANTITY)  # None: not counted yet
    expected = models.DecimalField(null=True, blank=True, **QUANTITY)  # records when counted
    counted_at = models.DateTimeField(null=True, blank=True)
    counted_by = models.ForeignKey(
        "accounts.Membership", on_delete=models.PROTECT, null=True, blank=True, related_name="+"
    )
    unit_cost = MoneyField(null=True, blank=True)

    class Meta:
        constraints = [
            models.UniqueConstraint(
                fields=["stocktake", "variant"],
                condition=models.Q(batch__isnull=True),
                name="stocktake_line_unique",
            ),
            models.UniqueConstraint(
                fields=["stocktake", "variant", "batch"],
                condition=models.Q(batch__isnull=False),
                name="stocktake_line_batch_unique",
            ),
        ]

    @property
    def difference(self):
        if self.counted is None or self.expected is None:
            return None
        return self.counted - self.expected
