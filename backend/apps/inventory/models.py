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


class StockMovement(AppendOnlyModel, TenantOwnedModel):
    """Ordered by `seq` (from the global change counter), never by timestamp: several
    movements can share a timestamp, and a ledger's running balance needs a strict order."""

    class Reason(models.TextChoices):
        OPENING = "opening"
        SALE = "sale"
        ADJUSTMENT = "adjustment"
        # receipt, return, transfer_in/out and stocktake arrive with later phases

    variant = models.ForeignKey("catalogue.Variant", on_delete=models.PROTECT, related_name="+")
    branch = models.ForeignKey("organisations.Branch", on_delete=models.PROTECT, related_name="+")
    qty_delta = models.DecimalField(**QUANTITY)
    reason = models.CharField(max_length=20, choices=Reason.choices)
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
