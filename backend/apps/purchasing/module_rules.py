"""What doc 27 asks of purchasing: why it cannot be turned off now (§4.2), and why a
product on an order cannot stop being counted (§5.7)."""

from django.db.models import F

from .models import PurchaseOrder, PurchaseOrderLine, Supplier


def orders_awaiting(product):
    """Goods are only received for counted products, so an order still expecting this one
    could never be completed."""
    unfinished = [
        PurchaseOrder.Status.DRAFT,
        PurchaseOrder.Status.ORDERED,
        PurchaseOrder.Status.PARTLY_RECEIVED,
    ]
    numbers = sorted(
        PurchaseOrderLine.objects.filter(
            variant__product=product,
            order__status__in=unfinished,
            quantity_ordered__gt=F("quantity_received"),
        )
        .values_list("order__number", flat=True)
        .distinct()
    )
    if not numbers:
        return None
    return (
        f"{product.name} is still expected on {', '.join(numbers)}. Receive, close or cancel "
        f"{'that order' if len(numbers) == 1 else 'those orders'} first."
    )


def purchasing_blockers():
    reasons = []
    waiting = [PurchaseOrder.Status.ORDERED, PurchaseOrder.Status.PARTLY_RECEIVED]
    orders = PurchaseOrder.objects.filter(status__in=waiting).count()
    if orders:
        reasons.append(f"{orders} purchase order{' is' if orders == 1 else 's are'} still open.")
    owed = Supplier.objects.filter(balance__gt=0).count()
    if owed:
        reasons.append(f"You still owe {owed} supplier{'' if owed == 1 else 's'}.")
    ahead = Supplier.objects.filter(balance__lt=0).count()
    if ahead:
        reasons.append(
            f"{ahead} supplier{' still holds' if ahead == 1 else 's still hold'} money of yours."
        )
    return reasons
