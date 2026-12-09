"""Read-only queries other modules may use (step 4.9)."""

from .models import StockLevel, StockMovement


def _branches(qs, branch_ids, branch_id):
    if branch_ids is not None:
        qs = qs.filter(branch_id__in=branch_ids)
    if branch_id:
        qs = qs.filter(branch_id=branch_id)
    return qs


def stock_levels_for_report(*, branch_ids=None, branch_id=None):
    """Every stock level of a stock-tracked product, with its CURRENT cost price."""
    qs = _branches(
        StockLevel.objects.filter(variant__product__track_stock=True), branch_ids, branch_id
    ).select_related("branch", "variant__product__category")
    return [
        {
            "variant_id": lv.variant_id,
            "product": lv.variant.product.name,
            "size": lv.variant.name,
            "category": lv.variant.product.category.name
            if lv.variant.product.category_id
            else None,
            "branch_name": lv.branch.name,
            "on_hand": lv.on_hand,
            "cost_price": lv.variant.cost_price,
            "is_active": lv.variant.is_active and lv.variant.product.is_active,
        }
        for lv in qs.order_by("variant__product__name", "variant__name", "branch__name")
    ]


def movements_for_report(*, start, end, branch_ids=None, branch_id=None):
    """Stock movements that happened in [start, end), in the order they were recorded."""
    qs = _branches(
        StockMovement.objects.filter(occurred_at__gte=start, occurred_at__lt=end),
        branch_ids,
        branch_id,
    ).select_related("branch", "variant__product")
    return [
        {
            "at": m.occurred_at,
            "product": m.variant.product.name,
            "size": m.variant.name,
            "branch_name": m.branch.name,
            "reason": m.reason,
            "qty_delta": m.qty_delta,
            "balance_after": m.balance_after,
            "unit_cost": m.unit_cost,
            "membership_id": m.actor_membership_id,
            "note": m.note,
            "source_type": m.source_type,
        }
        for m in qs.order_by("seq")
    ]


def audit_names():
    """Name lookups for the audit log (step 5.3)."""
    from .models import Stocktake, StockTransfer

    return {
        "stock_transfer": lambda ids: dict(
            StockTransfer.objects.filter(pk__in=ids).values_list("id", "number")
        ),
        "stocktake": lambda ids: dict(
            Stocktake.objects.filter(pk__in=ids).values_list("id", "number")
        ),
    }
