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
from apps.platform_core.errors import DomainError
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
        reversals=sales.reversals_for_summary(**scope),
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


def usage_counts():
    """{limit key: how many the business in context has}, counted as the limits are."""
    return {key: count() for key, count in _usage_counters().items()}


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


# ---------------------------------------------------------------- core reports (step 4.9)

MAX_REPORT_DAYS = 366


def run_report(*, catalogue_of_reports, key, date_from, date_to, branch_ids, branch_id, show_cost):
    """One core report for [date_from, date_to] (whole days, business timezone)."""
    from .reports import Context

    if date_to < date_from:
        raise DomainError("The end date is before the start date.", code="validation_error")
    days = (date_to - date_from).days + 1
    if days > MAX_REPORT_DAYS:
        raise DomainError(
            f"A report covers at most {MAX_REPORT_DAYS} days. Choose a shorter period.",
            code="period_too_long",
        )
    title, build = catalogue_of_reports[key]
    organisation = orgs.primary_organisation()
    start, _ = day_bounds(date_from, organisation.timezone)
    _, end = day_bounds(date_to, organisation.timezone)
    ctx = Context(
        start=start,
        end=end,
        days=[date_from + timedelta(days=i) for i in range(days)],
        branch_ids=branch_ids,
        branch_id=branch_id,
        currency=organisation.currency,
        tz=organisation.timezone,
        show_cost=show_cost,
    )
    return {
        "report": key,
        "title": title,
        "from": date_from.isoformat(),
        "to": date_to.isoformat(),
        "timezone": organisation.timezone,
        "currency": organisation.currency,
        "branch": str(branch_id) if branch_id else None,
        **build(ctx),
    }


def payment_mix(*, date_from, date_to):
    """The whole business's payment mix over whole days (step 6.7)."""
    from .payment_reports import payment_mix as build
    from .reports import Context

    organisation = orgs.primary_organisation()
    start, _ = day_bounds(date_from, organisation.timezone)
    _, end = day_bounds(date_to, organisation.timezone)
    ctx = Context(
        start=start,
        end=end,
        days=[],
        branch_ids=None,
        branch_id=None,
        currency=organisation.currency,
        tz=organisation.timezone,
        show_cost=False,
    )
    return {
        "from": date_from.isoformat(),
        "to": date_to.isoformat(),
        "currency": organisation.currency,
        **build(ctx, business_today()),
    }


def report_csv(report):
    """The report as CSV text: the same columns, rows and totals as on screen. Text that a
    spreadsheet would run as a formula is quoted with a leading apostrophe."""
    import csv
    import io

    out = io.StringIO()
    writer = csv.writer(out)
    columns = report["columns"]

    def cell(column, value):
        if value is None:
            return ""
        value = str(value)
        if column["kind"] == "text" and value[:1] in ("=", "+", "-", "@", "\t", "\r"):
            return "'" + value
        return value

    writer.writerow(c["label"] for c in columns)
    for row in report["rows"]:
        writer.writerow(cell(c, row.get(c["key"])) for c in columns)
    if report["totals"] is not None:
        first = columns[0]["key"]
        writer.writerow(
            "Total" if c["key"] == first else cell(c, report["totals"].get(c["key"]))
            for c in columns
        )
    return out.getvalue()
