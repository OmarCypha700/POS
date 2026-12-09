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


def expenses_for_shift(shift_id):
    """Expenses paid from a till shift (step 4.1): [{"method", "amount"}]."""
    return [
        {"method": e.method, "amount": e.amount} for e in Expense.objects.filter(shift_id=shift_id)
    ]


def audit_names():
    """Name lookups for the audit log (step 5.3)."""
    from .models import ExpenseCategory

    def expenses(ids):
        rows = Expense.objects.filter(pk__in=ids).values_list("id", "category__name")
        return {i: f"an expense ({name})" if name else "an expense" for i, name in rows}

    return {
        "expense": expenses,
        "expense_category": lambda ids: dict(
            ExpenseCategory.objects.filter(pk__in=ids).values_list("id", "name")
        ),
    }
