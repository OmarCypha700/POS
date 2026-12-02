"""Read-only queries other modules may use (step 3.5)."""

from .models import Expense


def expenses_for_summary(*, start, end, branch_ids=None, branch_id=None, device_id=None):
    """Expenses recorded (device time) in [start, end): [{"method", "amount"}]."""
    qs = Expense.objects.filter(occurred_at__gte=start, occurred_at__lt=end)
    if branch_ids is not None:
        qs = qs.filter(branch_id__in=branch_ids)
    if branch_id:
        qs = qs.filter(branch_id=branch_id)
    if device_id:
        qs = qs.filter(device_id=device_id)
    return [{"method": e.method, "amount": e.amount} for e in qs]
