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


def payments_for_shift(shift_id):
    """Debt payments taken in a till shift (step 4.1): [{"method", "amount" > 0}]."""
    qs = CustomerLedgerEntry.objects.filter(
        kind=CustomerLedgerEntry.Kind.PAYMENT, shift_id=shift_id
    )
    return [{"method": e.method, "amount": -e.amount} for e in qs]


def audit_names():
    """Name lookups for the audit log (step 5.3)."""
    return {
        "customer": lambda ids: dict(Customer.objects.filter(pk__in=ids).values_list("id", "name"))
    }


def recorded_payments_for_report(*, start, end, branch_ids=None, branch_id=None):
    """Debt payments by mobile money, card or bank typed in by staff (recorded, not checked
    with a provider) in [start, end) (step 6.5)."""
    qs = CustomerLedgerEntry.objects.filter(
        kind=CustomerLedgerEntry.Kind.PAYMENT,
        verification=CustomerLedgerEntry.Verification.RECORDED,
        occurred_at__gte=start,
        occurred_at__lt=end,
    )
    if branch_ids is not None:
        qs = qs.filter(branch_id__in=branch_ids)
    if branch_id:
        qs = qs.filter(branch_id=branch_id)
    qs = qs.select_related("customer", "register").order_by("occurred_at", "seq")
    return [
        {
            "at": e.occurred_at,
            "customer": e.customer.name,
            "receipt_no": e.receipt_no,
            "register_name": e.register.name if e.register_id else "",
            "membership_id": e.membership_id,
            "method": e.method,
            "amount": -e.amount,
            "reference": e.reference,
        }
        for e in qs
    ]
