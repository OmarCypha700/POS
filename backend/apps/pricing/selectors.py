"""Read-only queries other modules may use (reporting, step 6.6)."""

from .models import PaymentFeeSchedule


def fee_schedules():
    """Every schedule of the business, oldest first. Reports pick the one for each payment
    with `schedule_on`."""
    return list(PaymentFeeSchedule.objects.order_by("effective_from", "created_at"))


def schedule_on(schedules, *, provider, method, day):
    """The schedule for this way of paying on `day`, or None. Schedules never overlap."""
    for s in schedules:
        if s.provider == provider and s.method == method and s.applies_on(day):
            return s
    return None
