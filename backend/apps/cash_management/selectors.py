"""Read-only queries other modules may use (step 4.9)."""

from .models import Shift


def shifts_for_report(*, start, end, branch_ids=None, branch_id=None):
    """Shifts opened (device time) in [start, end), oldest first."""
    qs = Shift.objects.filter(opened_at__gte=start, opened_at__lt=end)
    if branch_ids is not None:
        qs = qs.filter(branch_id__in=branch_ids)
    if branch_id:
        qs = qs.filter(branch_id=branch_id)
    return [
        {
            "id": s.id,
            "branch_name": s.branch.name,
            "register_name": s.register.name,
            "status": s.status,
            "opened_at": s.opened_at,
            "opened_by": s.opened_by_id,
            "closed_at": s.closed_at,
            "closed_by": s.closed_by_id,
            "opening_float": s.opening_float,
            "expected_cash": s.expected_cash,
            "counted_cash": s.counted_cash,
            "difference": s.difference,
            "close_note": s.close_note,
        }
        for s in qs.select_related("branch", "register").order_by("opened_at")
    ]


def audit_names():
    """Name lookups for the audit log (step 5.3): a shift by its till and day."""

    def shifts(ids):
        rows = Shift.objects.filter(pk__in=ids).values_list("id", "register__name", "opened_at")
        return {i: f"{till} ({opened:%d %b %Y})" for i, till, opened in rows}

    return {"shift": shifts}
