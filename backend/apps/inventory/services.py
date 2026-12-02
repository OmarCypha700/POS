"""Stock movements. All stock changes go through record_movement(), which appends to the
ledger and updates the branch stock level in the same transaction."""

from decimal import Decimal

from django.db import transaction
from django.utils import timezone

from apps.audit import services as audit
from apps.platform_core.errors import DomainError
from apps.platform_core.models import next_change_seq
from apps.platform_core.money import validate_quantity

from .models import StockLevel, StockMovement


@transaction.atomic
def record_movement(
    *,
    variant,
    branch,
    qty_delta,
    reason,
    actor=None,
    source_type="",
    source_id=None,
    unit_cost=None,
    note="",
    occurred_at=None,
):
    """Append a movement and update the level. Stock may go negative: offline sales cannot
    be refused (doc 06 §7); the sales module raises a negative_stock conflict instead."""
    qty_delta = validate_quantity(qty_delta, allow_zero=False)
    level, _ = StockLevel.objects.select_for_update().get_or_create(
        variant=variant, branch=branch, defaults={"on_hand": Decimal("0")}
    )
    level.on_hand = level.on_hand + qty_delta
    level.save()
    movement = StockMovement.objects.create(
        variant=variant,
        branch=branch,
        qty_delta=qty_delta,
        reason=reason,
        source_type=source_type,
        source_id=source_id,
        unit_cost=unit_cost,
        note=note,
        actor_membership_id=getattr(actor, "pk", actor),
        occurred_at=occurred_at or timezone.now(),
        balance_after=level.on_hand,
        seq=next_change_seq(),
    )
    return movement, level


def on_hand(variant, branch):
    level = StockLevel.objects.filter(variant=variant, branch=branch).first()
    return level.on_hand if level else Decimal("0")


@transaction.atomic
def adjust_stock(*, actor, variant, branch, quantity_change=None, counted_quantity=None, note=""):
    """Manual adjustment by a change (+/-) or by a physical count."""
    if (quantity_change is None) == (counted_quantity is None):
        raise DomainError(
            "Give either quantity_change or counted_quantity.", code="validation_error"
        )
    if not variant.product.track_stock:
        raise DomainError("This product does not track stock.", code="stock_not_tracked")
    current = on_hand(variant, branch)
    if counted_quantity is not None:
        counted = validate_quantity(
            counted_quantity, field="Counted quantity", allow_negative=False
        )
        delta = counted - current
    else:
        delta = validate_quantity(quantity_change, field="Quantity change", allow_zero=False)
    if delta == 0:
        raise DomainError(
            "The count matches the recorded stock; nothing to adjust.", code="no_change"
        )
    # The first entry for a product at a branch is its opening stock.
    first_entry = not StockMovement.objects.filter(variant=variant, branch=branch).exists()
    movement, level = record_movement(
        variant=variant,
        branch=branch,
        qty_delta=delta,
        reason=StockMovement.Reason.OPENING if first_entry else StockMovement.Reason.ADJUSTMENT,
        actor=actor,
        unit_cost=variant.cost_price,
        note=note,
    )
    audit.record(
        action="stock.adjusted",
        target_type="variant",
        target_id=variant.id,
        actor=actor,
        branch=branch,
        before={"on_hand": str(current)},
        after={"on_hand": str(level.on_hand), "change": str(delta)},
        reason=note,
    )
    return movement, level


@transaction.atomic
def set_opening_stock(*, actor, variant, branch, quantity):
    quantity = validate_quantity(quantity, field="Opening stock", allow_negative=False)
    if StockMovement.objects.filter(variant=variant, branch=branch).exists():
        raise DomainError(
            "This product already has stock history here; use an adjustment.",
            code="opening_stock_exists",
        )
    if quantity == 0:
        return None
    movement, level = record_movement(
        variant=variant,
        branch=branch,
        qty_delta=quantity,
        reason=StockMovement.Reason.OPENING,
        actor=actor,
        unit_cost=variant.cost_price,
    )
    audit.record(
        action="stock.opening_set",
        target_type="variant",
        target_id=variant.id,
        actor=actor,
        branch=branch,
        after={"on_hand": str(level.on_hand)},
    )
    return movement
