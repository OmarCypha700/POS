"""Payments page (step 6.5, doc 21 §5.5): reconciliation lists built like the core reports
(reports.py), so the screen and the CSV are the same table.

- Payments through the provider, and by day: what the provider confirmed to the server.
- Recorded, not confirmed: mobile money, card and bank payments typed in by staff.
- Paid, not used: confirmed by the provider but on no sale.
- Still waiting: open after the till stopped waiting.
- Refunds through the provider (step 6.4): each with its own status; one the provider refused
  stays on the list as refused until a manager closes it with a note.
- Settlements and their differences: what the provider says it paid out, against our payments.
  Nothing is changed to make them match.

Rows may carry `_id` and `_actions` (not columns, so not in the CSV) for the screen's buttons.
"""

from collections import defaultdict
from datetime import timedelta
from decimal import Decimal

from django.utils import timezone

from apps.accounts import selectors as accounts
from apps.customers import selectors as customers
from apps.payments import providers
from apps.payments import selectors as payments
from apps.platform_core.money import minor_units
from apps.pricing import calc
from apps.pricing import selectors as pricing
from apps.pricing import services as fees
from apps.sales import selectors as sales

from .reports import METHOD_LABELS, ZERO, _table, col

STATUS_LABELS = {
    "requested": "Asked",
    "pending": "Waiting for the customer",
    "succeeded": "Paid, confirmed",
    "failed": "Did not go through",
    "cancelled": "Cancelled at the till",
    "expired": "No answer (expired)",
    "mismatch": "Different amount: check it",
}
CONFIRMED_BY = {
    "signed_webhook": "Provider's notice, then server check",
    "server_check": "Server check",
}
NETWORKS = {"mtn": "MTN", "telecel": "Telecel", "airteltigo": "AirtelTigo"}
NOT_SETTLED_AFTER = timedelta(days=2)
WHOLE_BUSINESS_NOTE = (
    "Settlements cover the whole business, so they are shown only to people with access to "
    "all of it."
)


def _channel(row):
    if row["channel"] == "link":  # a checkout page from a QR code (step 6.3)
        paid = row.get("paid_method") or ""
        return f"QR code, {METHOD_LABELS.get(paid, paid)}" if paid else "QR code"
    network = NETWORKS.get(row["network"], row["network"])
    return f"{METHOD_LABELS.get(row['channel'], row['channel'])} ({network})" if network else ""


def _people(rows):
    return accounts.member_names(r["membership_id"] for r in rows)


def _actions(row):
    if row["status"] in ("requested", "pending"):
        return ["check"]
    if row["status"] == "succeeded" and not row["used_sale_id"]:
        return ["attach"]
    return []


def provider_payments(ctx):
    found = payments.attempts_for_report(start=ctx.start, end=ctx.end, **ctx.scope)
    names = _people(found)
    receipts = sales.receipt_numbers(r["used_sale_id"] for r in found)
    rows = []
    for r in found:
        paid = r["status"] == "succeeded"
        if r["used_sale_id"]:
            sale = receipts.get(r["used_sale_id"], "A sale")
            if r["attached_by_id"]:
                sale += " (attached by a manager)"
        else:
            sale = "Not used" if paid else ""
        status = STATUS_LABELS.get(r["status"], r["status"])
        if r["status"] == "mismatch":
            status += f" (provider: {ctx.money(r['confirmed_amount'])})"
        rows.append(
            {
                "_id": str(r["id"]),
                "_actions": _actions(r),
                "at": ctx.when(r["at"]),
                "till": r["register_name"],
                "staff": names.get(r["membership_id"], ""),
                "channel": _channel(r),
                "customer": r["customer_phone"],
                "status": status,
                "asked": ctx.money(r["amount"]),
                "confirmed": ctx.money(r["confirmed_amount"]) if paid else None,
                "fee": ctx.money(r["provider_fee"]) if paid else None,
                "confirmed_by": CONFIRMED_BY.get(r["verification_source"], ""),
                "sale": sale,
                "reference": r["reference"],
            }
        )
    columns = [
        col("at", "Asked at", "datetime"),
        col("till", "Till"),
        col("staff", "Staff"),
        col("channel", "Paid by"),
        col("customer", "Customer's number"),
        col("status", "Status"),
        col("asked", "Amount asked", "money"),
        col("confirmed", "Confirmed by the provider", "money"),
        col("fee", "Fee the provider reported", "money"),
        col("confirmed_by", "How it was confirmed"),
        col("sale", "Sale"),
        col("reference", "Reference"),
    ]
    notes = [
        "Confirmed means the server asked the provider itself and the provider said it was "
        "paid, for the amount asked. Nothing a phone, a screenshot or the till says counts.",
        "Fees are shown only where the provider reported them.",
    ]
    table = _table(ctx, columns, rows, notes, totals_of=["confirmed", "fee"])
    if table["totals"] and not any(r["fee"] for r in rows):
        table["totals"]["fee"] = None  # no fee reported: blank, not 0.00
    return table


def provider_by_day(ctx):
    found = payments.attempts_for_report(start=ctx.start, end=ctx.end, **ctx.scope)
    days = defaultdict(
        lambda: {"count": 0, "confirmed": ZERO, "fees": None, "not_used": 0, "not_paid": 0}
    )
    for r in found:
        d = days[ctx.day(r["at"])]
        if r["status"] == "succeeded":
            d["count"] += 1
            d["confirmed"] += r["confirmed_amount"]
            if r["provider_fee"] is not None:
                d["fees"] = (d["fees"] or ZERO) + r["provider_fee"]
            d["not_used"] += 0 if r["used_sale_id"] else 1
        elif r["status"] in ("failed", "cancelled", "expired", "mismatch"):
            d["not_paid"] += 1
    rows = [
        {
            "day": day.isoformat(),
            "count": d["count"],
            "confirmed": ctx.money(d["confirmed"]),
            "fees": ctx.money(d["fees"]),
            "not_used": d["not_used"],
            "not_paid": d["not_paid"],
        }
        for day, d in sorted(days.items())
    ]
    columns = [
        col("day", "Day"),
        col("count", "Payments confirmed", "count"),
        col("confirmed", "Amount confirmed", "money"),
        col("fees", "Fees the provider reported", "money"),
        col("not_used", "Paid, not used", "count"),
        col("not_paid", "Not paid (failed, cancelled, no answer, different amount)", "count"),
    ]
    notes = [
        "Days with no payments asked through the provider are left out. Fees are blank where "
        "the provider reported none.",
    ]
    return _table(ctx, columns, rows, notes)


def recorded(ctx):
    found = [
        {**t, "for": f"Sale {t['receipt_no']}"}
        for t in sales.recorded_tenders_for_report(start=ctx.start, end=ctx.end, **ctx.scope)
    ] + [
        {**p, "for": f"Debt payment: {p['customer']}"}
        for p in customers.recorded_payments_for_report(start=ctx.start, end=ctx.end, **ctx.scope)
    ]
    found.sort(key=lambda r: r["at"])
    names = _people(found)
    rows = [
        {
            "at": ctx.when(r["at"]),
            "till": r["register_name"],
            "staff": names.get(r["membership_id"], ""),
            "method": METHOD_LABELS.get(r["method"], r["method"]),
            "amount": ctx.money(r["amount"]),
            "reference": r["reference"],
            "for": r["for"],
        }
        for r in found
    ]
    columns = [
        col("at", "When", "datetime"),
        col("till", "Till"),
        col("staff", "Staff"),
        col("method", "Method"),
        col("amount", "Amount", "money"),
        col("reference", "Reference typed in"),
        col("for", "For"),
    ]
    notes = [
        "Typed in by staff and not checked with a provider. Check them against the "
        "provider's own app or statement.",
    ]
    return _table(ctx, columns, rows, notes)


REFUND_STATUS_LABELS = {
    "awaiting_approval": "Waiting for a manager",
    "to_send": "Approved, being sent",
    "pending": "Sent, provider processing",
    "needs_attention": "Provider needs the customer's details",
    "processed": "Refunded",
    "failed": "Refused by the provider",
    "cancelled": "Closed without refund",
}
REFUND_SOURCES = {"reversal": "Void or return", "not_used": "Paid, not used"}


def _refund_actions(row):
    if row["status"] == "awaiting_approval":
        return ["approve", "close"]
    if row["status"] == "failed":
        return ["close"]
    if row["status"] in ("to_send", "pending", "needs_attention"):
        return ["check_refund"]
    return []


def provider_refunds(ctx):
    found = payments.refunds_for_report(start=ctx.start, end=ctx.end, **ctx.scope)
    names = accounts.member_names(
        m for r in found for m in (r["requested_by_id"], r["approved_by_id"], r["decided_by_id"])
    )
    receipts = sales.receipt_numbers(r["sale_id"] for r in found if r["sale_id"])
    rows = []
    for r in found:
        status = REFUND_STATUS_LABELS.get(r["status"], r["status"])
        if r["status"] in ("failed", "needs_attention") and r["message"]:
            status += f": {r['message']}"
        if r["status"] == "cancelled" and r["decision_note"]:
            status += f" ({r['decision_note']})"
        rows.append(
            {
                "_id": str(r["id"]),
                "_actions": _refund_actions(r),
                "at": ctx.when(r["at"]),
                "source": REFUND_SOURCES.get(r["source"], r["source"]),
                "sale": receipts.get(r["sale_id"], "") if r["sale_id"] else "",
                "customer": r["customer_phone"],
                "amount": ctx.money(r["amount"]),
                "status": status,
                "reason": r["reason"],
                "asked_by": names.get(r["requested_by_id"], ""),
                "approved_by": names.get(r["approved_by_id"], ""),
                "finished": ctx.when(r["finished_at"]),
                "payment_reference": r["payment_reference"],
                "reference": r["reference"],
            }
        )
    columns = [
        col("at", "Asked at", "datetime"),
        col("source", "From"),
        col("sale", "Sale"),
        col("customer", "Customer's number"),
        col("amount", "Amount", "money"),
        col("status", "Status"),
        col("reason", "Reason"),
        col("asked_by", "Asked by"),
        col("approved_by", "Approved by"),
        col("finished", "Finished", "datetime"),
        col("payment_reference", "Payment's reference"),
        col("reference", "Refund reference"),
    ]
    notes = [
        "Money sent back through the payment provider. Those not finished are shown whatever "
        "the dates chosen.",
        "A refund is sent only once approved. One the provider refused is never counted as "
        "refunded: give the money back another way, then close it with a note.",
        "When the provider needs the customer's details, finish the refund in the provider's "
        "own dashboard.",
    ]
    return _table(ctx, columns, rows, notes)


def not_used(ctx):
    found = [
        r
        for r in payments.attempts_for_report(
            start=ctx.start, end=ctx.end, status="succeeded", **ctx.scope
        )
        if not r["used_sale_id"]
    ]
    names = _people(found)
    refunded = payments.refunded_by_attempt(r["id"] for r in found)
    rows = []
    for r in found:
        back = refunded.get(r["id"], ZERO)
        left = (r["confirmed_amount"] or ZERO) - back
        rows.append(
            {
                "_id": str(r["id"]),
                "_actions": ["attach", "refund"]
                if left > 0 and not back
                else ["refund"]
                if left > 0
                else [],
                "_refundable": str(left) if left > 0 else "0",
                "at": ctx.when(r["verified_at"] or r["at"]),
                "till": r["register_name"],
                "staff": names.get(r["membership_id"], ""),
                "customer": r["customer_phone"],
                "amount": ctx.money(r["confirmed_amount"]),
                "refunded": ctx.money(back) if back else None,
                "reference": r["reference"],
                "provider_reference": r["provider_reference"],
            }
        )
    columns = [
        col("at", "Paid at", "datetime"),
        col("till", "Till"),
        col("staff", "Asked by"),
        col("customer", "Customer's number"),
        col("amount", "Amount", "money"),
        col("refunded", "Refunded through the provider", "money"),
        col("reference", "Reference"),
        col("provider_reference", "Provider's reference"),
    ]
    notes = [
        "The customer paid through the provider but no sale used the payment, for example "
        "because the sale was finished another way.",
        "Attach each one to the sale it paid for, with a reason, or refund it through the "
        "provider (a manager's decision, recorded in the audit log).",
    ]
    return _table(ctx, columns, rows, notes)


def waiting(ctx):
    found = payments.still_waiting(**ctx.scope)
    names = _people(found)
    rows = [
        {
            "_id": str(r["id"]),
            "_actions": ["check"],
            "at": ctx.when(r["at"]),
            "till": r["register_name"],
            "staff": names.get(r["membership_id"], ""),
            "customer": r["customer_phone"],
            "amount": ctx.money(r["amount"]),
            "status": STATUS_LABELS.get(r["status"], r["status"]),
            "checked": ctx.when(r["last_checked_at"]),
        }
        for r in found
    ]
    columns = [
        col("at", "Asked at", "datetime"),
        col("till", "Till"),
        col("staff", "Asked by"),
        col("customer", "Customer's number"),
        col("amount", "Amount", "money"),
        col("status", "Status"),
        col("checked", "Last checked", "datetime"),
    ]
    notes = [
        "Payments the till stopped waiting for (after 3 minutes) that the provider has not "
        "answered yet, whatever the dates chosen. Check now asks the provider; they are also "
        "checked on a schedule for 24 hours.",
    ]
    return _table(ctx, columns, rows, notes)


def _whole_business(ctx, columns, notes):
    if ctx.scope["branch_ids"] is not None:
        return _table(ctx, columns, [], [WHOLE_BUSINESS_NOTE])
    if ctx.scope["branch_id"]:
        notes = [*notes, "Settlements are for the whole business: the branch chosen is ignored."]
    return None, notes


def _differences(ctx, found):
    """(settlement id -> count, rows) of every difference between settlements and payments."""
    ours = payments.confirmed_by_reference(
        i["reference"] for s in found for i in s["items"] if i["reference"]
    )
    counts, rows = defaultdict(int), []

    def add(s, reference, what, settled=None, our=None):
        counts[s["id"] if s else None] += 1
        rows.append(
            {
                "settled_at": ctx.when(s["settled_at"]) if s else None,
                "settlement": s["settlement_id"] if s else "",
                "reference": reference,
                "what": what,
                "settled": ctx.money(settled),
                "ours": ctx.money(our),
            }
        )

    for s in found:
        items_total = sum((i["amount"] for i in s["items"]), ZERO)
        if items_total != s["gross_amount"]:
            add(
                s,
                "",
                "The settlement's total is not the sum of its payments",
                s["gross_amount"],
                items_total,
            )
        if s["fees"] is not None and s["gross_amount"] - s["fees"] != s["net_amount"]:
            add(
                s,
                "",
                "Paid out is not the total less the fees",
                s["net_amount"],
                s["gross_amount"] - s["fees"],
            )
        for i in s["items"]:
            mine = ours.get(i["reference"])
            if mine is None:
                add(
                    s,
                    i["reference"] or i["provider_reference"],
                    "No payment here has this reference",
                    i["amount"],
                )
            elif mine["status"] != "succeeded":
                label = STATUS_LABELS.get(mine["status"], mine["status"])
                add(
                    s,
                    i["reference"],
                    f"Settled, but the payment here is: {label}",
                    i["amount"],
                    mine["amount"],
                )
            elif i["amount"] != mine["confirmed_amount"]:
                add(
                    s,
                    i["reference"],
                    "Settled a different amount than was confirmed",
                    i["amount"],
                    mine["confirmed_amount"],
                )
    # Confirmed payments of the period the provider should have paid out by now.
    confirmed = payments.attempts_for_report(start=ctx.start, end=ctx.end, status="succeeded")
    settled = payments.settled_references(r["reference"] for r in confirmed)
    due = timezone.now() - NOT_SETTLED_AFTER
    for r in confirmed:
        if r["reference"] not in settled and (r["verified_at"] or r["at"]) < due:
            add(
                None,
                r["reference"],
                "Confirmed over 2 days ago, in no settlement fetched",
                None,
                r["confirmed_amount"],
            )
    return counts, rows


def _settlements_in_view(ctx):
    # Settlements paid out in the period, and a day after it (paid out the next day).
    return payments.settlements_for_report(start=ctx.start, end=ctx.end + timedelta(days=1))


def settlements(ctx):
    columns = [
        col("settled_at", "Paid out", "datetime"),
        col("settlement", "Provider's settlement"),
        col("status", "Status"),
        col("payments", "Payments", "count"),
        col("gross", "Total", "money"),
        col("fees", "Fees the provider reported", "money"),
        col("net", "Paid into your account", "money"),
        col("differences", "Differences", "count"),
    ]
    notes = [
        "As the provider reported them: fetch them first. Settlements paid out the day after "
        "the period are included.",
        "Differences are listed under Settlement differences; nothing is changed to make "
        "them match.",
    ]
    limited = _whole_business(ctx, columns, notes)
    if isinstance(limited, dict):
        return limited
    _, notes = limited
    found = _settlements_in_view(ctx)
    counts, _ = _differences(ctx, found)
    rows = [
        {
            "settled_at": ctx.when(s["settled_at"]),
            "settlement": s["settlement_id"],
            "status": s["status"],
            "payments": len(s["items"]),
            "gross": ctx.money(s["gross_amount"]),
            "fees": ctx.money(s["fees"]),
            "net": ctx.money(s["net_amount"]),
            "differences": counts.get(s["id"], 0),
        }
        for s in found
    ]
    return _table(ctx, columns, rows, notes, totals_of=["payments", "gross", "fees", "net"])


def settlement_differences(ctx):
    columns = [
        col("settled_at", "Paid out", "datetime"),
        col("settlement", "Provider's settlement"),
        col("reference", "Reference"),
        col("what", "What differs"),
        col("settled", "Provider's amount", "money"),
        col("ours", "Our amount", "money"),
    ]
    notes = [
        "Each difference between what the provider paid out and the payments confirmed here. "
        "Nothing is changed to make them match.",
    ]
    limited = _whole_business(ctx, columns, notes)
    if isinstance(limited, dict):
        return limited
    _, notes = limited
    _, rows = _differences(ctx, _settlements_in_view(ctx))
    return _table(ctx, columns, rows, notes, totals_of=[])


def _way_label(provider, method):
    label = METHOD_LABELS.get(method, method)
    if not provider:
        return label if method == "cash" else f"{label} (recorded at the till)"
    adapter = providers.get(provider)
    return f"{label} through {adapter.name if adapter else provider}"


def _describe(ctx, schedule):
    parts = [f"{schedule.rate_percent.normalize():f} %"]
    if schedule.fixed:
        parts.append(f"+ {ctx.money(schedule.fixed)}")
    if schedule.minimum is not None:
        parts.append(f"at least {ctx.money(schedule.minimum)}")
    if schedule.cap is not None:
        parts.append(f"at most {ctx.money(schedule.cap)}")
    return f"{' '.join(parts)} (checked {schedule.checked_on}: {schedule.source})"


def _percent_of(part, whole):
    if not whole or part is None:
        return None
    return f"{(Decimal(part) * 100 / whole).quantize(Decimal('0.01'))} %"


def payment_cost(ctx):
    """What taking payments cost in the period (step 6.6, doc 21 §5.6): the fee the provider
    reported where it did, otherwise the business's own schedule for that day, marked
    estimated. Nothing is counted for a way of paying with no schedule."""
    schedules = pricing.fee_schedules()
    groups = defaultdict(
        lambda: {
            "count": 0,
            "amount": ZERO,
            "reported": None,
            "estimated": None,
            "used": {},
            "missing": 0,
        }
    )

    def add(provider, method, at, amount, reported=None):
        g = groups[(provider, method)]
        g["count"] += 1
        g["amount"] += amount
        if reported is not None:
            g["reported"] = (g["reported"] or ZERO) + reported
            return
        schedule = pricing.schedule_on(schedules, provider=provider, method=method, day=ctx.day(at))
        if schedule is None:
            g["missing"] += 1
            return
        g["estimated"] = (g["estimated"] or ZERO) + calc.fee(
            amount, schedule, places=minor_units(ctx.currency)
        )
        g["used"][schedule.pk] = schedule

    for r in payments.attempts_for_report(
        start=ctx.start, end=ctx.end, status="succeeded", **ctx.scope
    ):
        add(
            r["provider"],
            r["paid_method"] or r["channel"],
            r["verified_at"] or r["at"],
            r["confirmed_amount"],
            r["provider_fee"],
        )
    for t in sales.tenders_for_fees(start=ctx.start, end=ctx.end, **ctx.scope):
        add("", t["method"], t["at"], t["amount"])

    rows, total_amount, total_fees, any_fee = [], ZERO, ZERO, False
    for (provider, method), g in sorted(groups.items(), key=lambda kv: (kv[0][0] != "", kv[0])):
        fee_total = None
        if g["reported"] is not None or g["estimated"] is not None:
            fee_total = (g["reported"] or ZERO) + (g["estimated"] or ZERO)
            total_fees += fee_total
            any_fee = True
        total_amount += g["amount"]
        notes = []
        if g["missing"]:
            if method == "cash" and not provider:
                notes.append("No fee: no schedule entered for cash")
            else:
                notes.append(
                    f"{g['missing']} with no schedule for their day and no fee from the "
                    "provider: nothing counted for them"
                )
        if any(fees.is_stale(s) for s in g["used"].values()):
            notes.append("A schedule was checked over 6 months ago: check it again")
        rows.append(
            {
                "way": _way_label(provider, method),
                "payments": g["count"],
                "amount": ctx.money(g["amount"]),
                "reported": ctx.money(g["reported"]),
                "estimated": ctx.money(g["estimated"]),
                "fees": ctx.money(fee_total),
                "share": _percent_of(fee_total, g["amount"]),
                "schedule": "; ".join(_describe(ctx, s) for s in g["used"].values()),
                "note": "; ".join(notes),
            }
        )
    columns = [
        col("way", "Way of paying"),
        col("payments", "Payments", "count"),
        col("amount", "Amount taken", "money"),
        col("reported", "Fees the provider reported", "money"),
        col("estimated", "Fees estimated from your schedule", "money"),
        col("fees", "Fees in all", "money"),
        col("share", "Fees as a share of the amount"),
        col("schedule", "Schedule used"),
        col("note", "Note"),
    ]
    notes = [
        "Fees come only from the provider's own report or from the schedules your business "
        "entered, with where you checked them. Estimated fees are worked out payment by "
        "payment from the schedule for that day; we supply no rates.",
        "Credit sales and debt payments are left out. Tax on fees is not included yet.",
    ]
    table = _table(
        ctx, columns, rows, notes, totals_of=["payments", "amount", "reported", "estimated", "fees"]
    )
    if table["totals"]:
        for key in ("reported", "estimated", "fees"):
            if not any(r[key] for r in rows):
                table["totals"][key] = None
        table["totals"]["share"] = _percent_of(total_fees, total_amount) if any_fee else None
    return table


PAYMENT_REPORTS = {
    "provider-payments": ("Payments through the provider", provider_payments),
    "by-day": ("Confirmed payments by day", provider_by_day),
    "recorded": ("Recorded, not confirmed", recorded),
    "not-used": ("Paid, not used", not_used),
    "waiting": ("Still waiting", waiting),
    "refunds": ("Refunds through the provider", provider_refunds),
    "settlements": ("Settlements", settlements),
    "settlement-differences": ("Settlement differences", settlement_differences),
    "payment-cost": ("What payments cost", payment_cost),
}


def payment_mix(ctx, today):
    """How customers paid in the period, as shares of the money taken (step 6.7): the payment
    mix the pricing assistant starts from. Each way of paying names the business's fee
    schedule for `today`, if any. Shares add up to exactly 100 (the largest takes the
    rounding)."""
    schedules = pricing.fee_schedules()
    groups = defaultdict(lambda: {"count": 0, "amount": ZERO})
    for r in payments.attempts_for_report(
        start=ctx.start, end=ctx.end, status="succeeded", **ctx.scope
    ):
        g = groups[(r["provider"], r["paid_method"] or r["channel"])]
        g["count"] += 1
        g["amount"] += r["confirmed_amount"] or ZERO
    for t in sales.tenders_for_fees(start=ctx.start, end=ctx.end, **ctx.scope):
        g = groups[("", t["method"])]
        g["count"] += 1
        g["amount"] += t["amount"]
    total = sum((g["amount"] for g in groups.values()), ZERO)
    names = {code: a.name for code, a in providers.registry().items()}
    lines = []
    for (provider, method), g in sorted(groups.items(), key=lambda kv: -kv[1]["amount"]):
        if g["amount"] <= 0:
            continue
        schedule = pricing.schedule_on(schedules, provider=provider, method=method, day=today)
        label = METHOD_LABELS.get(method, method)
        lines.append(
            {
                "provider": provider,
                "method": method,
                "label": f"{label} ({names.get(provider, provider)})" if provider else label,
                "payments": g["count"],
                "amount": ctx.money(g["amount"]),
                "share_percent": (g["amount"] * 100 / total).quantize(Decimal("0.01")),
                "schedule": str(schedule.pk) if schedule else None,
            }
        )
    if lines:
        lines[0]["share_percent"] += Decimal(100) - sum(x["share_percent"] for x in lines)
    for x in lines:
        x["share_percent"] = str(x["share_percent"])
    return {"total": ctx.money(total), "lines": lines}
