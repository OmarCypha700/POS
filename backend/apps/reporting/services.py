"""Daily summary on the server (step 3.5, doc 13 §3).

A "day" is a calendar day in the business's timezone (organisation.timezone, D10), and
records are placed by the time the device recorded them, the same rule the device uses, so a
device's own summary and the server's summary for that device agree once it has synced.
"""

from datetime import datetime, time, timedelta
from zoneinfo import ZoneInfo

from apps.accounts import selectors as accounts
from apps.catalogue import selectors as catalogue
from apps.customers import selectors as customers
from apps.expenses import selectors as expenses
from apps.organisations import selectors as organisations
from apps.organisations import services as orgs
from apps.sales import selectors as sales
from apps.subscriptions import services as subscriptions

from .calc import summarise


def day_bounds(day, tz_name):
    """[start, end) of `day` in the timezone, as aware datetimes. Handles DST: the day is
    from local midnight to the next local midnight."""
    zone = ZoneInfo(tz_name)
    start = datetime.combine(day, time.min, tzinfo=zone)
    end = datetime.combine(day + timedelta(days=1), time.min, tzinfo=zone)
    return start, end


def business_today():
    zone = ZoneInfo(orgs.primary_organisation().timezone)
    return datetime.now(zone).date()


def daily_summary(*, day, branch_ids=None, branch_id=None, device_id=None):
    """`branch_ids`: None for every branch (and business-wide records), or the set the
    viewer is limited to. `branch_id` / `device_id` narrow further."""
    organisation = orgs.primary_organisation()
    start, end = day_bounds(day, organisation.timezone)
    scope = {
        "start": start,
        "end": end,
        "branch_ids": branch_ids,
        "branch_id": branch_id,
        "device_id": device_id,
    }
    figures = summarise(
        currency=organisation.currency,
        sales=sales.sales_for_summary(**scope),
        payments=customers.payments_for_summary(**scope),
        expenses=expenses.expenses_for_summary(**scope),
    )
    return {
        "date": day.isoformat(),
        "timezone": organisation.timezone,
        "from": start.isoformat(),
        "to": end.isoformat(),
        "currency": organisation.currency,
        "branch": str(branch_id) if branch_id else None,
        "device": str(device_id) if device_id else None,
        **figures,
    }


def _usage_counters():
    # Each count is the one the module itself checks the limit against.
    return {
        "limits.branches": organisations.active_branch_count,
        "limits.registers": organisations.active_register_count,
        "limits.staff": accounts.active_staff_count,
        "limits.devices": accounts.active_device_count,
        "limits.products": catalogue.active_product_count,
        "limits.customers": customers.active_customer_count,
    }


def plan_usage():
    """How much of each plan limit the business uses. Limits come from plan data."""
    sub = subscriptions.current_subscription()
    granted = subscriptions.entitlements()
    items = []
    for key, count in _usage_counters().items():
        if key not in granted:
            continue
        items.append({"key": key, "used": count(), "limit": granted[key]})
    return {"plan_code": sub.plan.code, "plan_name": sub.plan.name, "items": items}
