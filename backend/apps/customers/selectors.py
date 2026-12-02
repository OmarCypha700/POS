"""Read-only queries other modules may use (step 3.5)."""

from .models import Customer, CustomerLedgerEntry


def payments_for_summary(*, start, end, branch_ids=None, branch_id=None, device_id=None):
    """Debt payments taken (device time) in [start, end): [{"method", "amount" > 0}].
    Payments taken on a device that is not a till have no branch: only members not limited
    to branches see them."""
    qs = CustomerLedgerEntry.objects.filter(
        kind=CustomerLedgerEntry.Kind.PAYMENT, occurred_at__gte=start, occurred_at__lt=end
    )
    if branch_ids is not None:
        qs = qs.filter(branch_id__in=branch_ids)
    if branch_id:
        qs = qs.filter(branch_id=branch_id)
    if device_id:
        qs = qs.filter(device_id=device_id)
    return [{"method": e.method, "amount": -e.amount} for e in qs]


def active_customer_count():
    """Counted the same way as the customers limit (customers.services)."""
    return Customer.objects.filter(is_active=True).count()
