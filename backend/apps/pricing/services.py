"""Payment fee schedules (step 6.6, doc 21 §5.6). Online only: ordinary API calls.

Rules:
- Every schedule says where and when the business checked it. We ship none.
- A schedule is never changed once entered, except its end date and note. To change a rate,
  end the old one and enter a new one.
- Two schedules for the same way of paying never cover the same day.
"""

from datetime import date, timedelta
from decimal import ROUND_HALF_UP, Decimal, InvalidOperation

from django.db import transaction
from django.utils import timezone

from apps.audit import services as audit
from apps.organisations import services as orgs
from apps.payments import providers
from apps.platform_core.errors import DomainError, NotFoundError
from apps.platform_core.money import format_money, validate_money

from . import calc
from .models import PaymentFeeSchedule

MANAGE = "pricing.fees.manage"
STALE_AFTER = timedelta(days=183)  # doc 21 risk table: a schedule checked over 6 months ago
FIELDS = [
    "provider",
    "method",
    "rate_percent",
    "fixed",
    "cap",
    "minimum",
    "currency",
    "effective_from",
    "effective_to",
    "source",
    "checked_on",
    "note",
]
MAX_MIX = 10


def _currency():
    return orgs.primary_organisation().currency


def _invalid(message, field):
    return DomainError(message, code="validation_error", extra={"field": field})


def _text(value, limit, field, *, required=False):
    value = (value or "").strip()
    if required and not value:
        raise _invalid(
            "Say where you checked these fees, for example the provider's pricing "
            "page or a letter from them.",
            field,
        )
    if len(value) > limit:
        raise _invalid(f"Keep it under {limit} characters.", field)
    return value


def _percent(value, field="rate_percent"):
    try:
        rate = Decimal(str(value))
    except (InvalidOperation, ValueError):
        raise _invalid("Enter the rate as a number, for example 1.5 for 1.5 %.", field) from None
    if not rate.is_finite() or rate < 0 or rate >= 100:
        raise _invalid("The rate must be at least 0 % and under 100 %.", field)
    if rate != rate.quantize(Decimal("0.0001")):
        raise _invalid("The rate can have at most 4 decimal places.", field)
    return rate


def share_percent(value, field):
    """A way of paying's share of a payment mix: 0 to 100 % (all of it is allowed)."""
    try:
        share = Decimal(str(value))
    except (InvalidOperation, ValueError):
        raise _invalid("Enter the share as a number, for example 40.", field) from None
    if not share.is_finite() or share < 0 or share > 100:
        raise _invalid("A share must be from 0 to 100 %.", field)
    if share != share.quantize(Decimal("0.0001")):
        raise _invalid("A share can have at most 4 decimal places.", field)
    return share


def _money(value, field, label):
    if value is None or value == "":
        return None
    try:
        return validate_money(value, _currency(), field=label)
    except DomainError as err:
        err.extra = {"field": field}
        raise


def _way(provider, method):
    if method not in PaymentFeeSchedule.Method.values:
        raise _invalid("Choose cash, mobile money, card or bank transfer.", "method")
    if provider:
        adapter = providers.get(provider)
        if adapter is None:
            raise DomainError(
                "No such payment provider here.",
                code="unknown_provider",
                extra={"field": "provider"},
            )
        if method not in adapter.channels and method not in adapter.link_methods:
            raise _invalid("This provider does not take that way of paying here.", "method")
    return provider, method


def _ensure_no_overlap(schedule):
    others = PaymentFeeSchedule.objects.filter(
        provider=schedule.provider, method=schedule.method
    ).exclude(pk=schedule.pk)
    for other in others:
        ends = other.effective_to or date.max
        mine = schedule.effective_to or date.max
        if other.effective_from <= mine and schedule.effective_from <= ends:
            raise DomainError(
                "Another schedule for this way of paying covers some of the same days "
                f"(from {other.effective_from}). End it first.",
                code="fee_schedule_overlap",
                extra={"field": "effective_from", "schedule": str(other.pk)},
            )


def _snapshot(schedule):
    snap = audit.snapshot(schedule, FIELDS)
    for field in ("fixed", "cap", "minimum"):
        snap[field] = format_money(getattr(schedule, field), schedule.currency)
    snap["rate_percent"] = str(schedule.rate_percent)
    return snap


def get_schedule(schedule_id, *, lock=False):
    qs = PaymentFeeSchedule.objects.all()
    if lock:
        qs = qs.select_for_update()
    schedule = qs.filter(pk=schedule_id).first()
    if schedule is None:
        raise NotFoundError("No such fee schedule.")
    return schedule


@transaction.atomic
def create_schedule(
    *,
    actor,
    method,
    rate_percent,
    source,
    checked_on,
    effective_from,
    provider="",
    fixed=None,
    cap=None,
    minimum=None,
    effective_to=None,
    note="",
):
    provider, method = _way((provider or "").strip(), method)
    if checked_on > timezone.localdate():
        raise _invalid("The day you checked cannot be in the future.", "checked_on")
    if effective_to is not None and effective_to < effective_from:
        raise _invalid("The last day cannot be before the first day.", "effective_to")
    fixed = _money(fixed, "fixed", "Fixed amount") or Decimal(0)
    cap = _money(cap, "cap", "Most charged")
    minimum = _money(minimum, "minimum", "Least charged")
    if cap is not None and cap <= 0:
        raise _invalid("The most charged must be more than 0, or left empty.", "cap")
    if cap is not None and minimum is not None and minimum > cap:
        raise _invalid("The least charged cannot be more than the most charged.", "minimum")
    schedule = PaymentFeeSchedule(
        provider=provider,
        method=method,
        rate_percent=_percent(rate_percent),
        fixed=fixed,
        cap=cap,
        minimum=minimum,
        currency=_currency(),
        effective_from=effective_from,
        effective_to=effective_to,
        source=_text(source, 300, "source", required=True),
        checked_on=checked_on,
        note=_text(note, 300, "note"),
        created_by=actor,
    )
    _ensure_no_overlap(schedule)
    schedule.save()
    audit.record(
        action="pricing.fee_schedule_created",
        target_type="payment_fee_schedule",
        target_id=schedule.id,
        actor=actor,
        after=_snapshot(schedule),
    )
    return schedule


@transaction.atomic
def update_schedule(schedule_id, *, actor, **changes):
    """Only the end date and the note change; the rates never do (see the module notes)."""
    unknown = set(changes) - {"effective_to", "note"}
    if unknown:
        raise DomainError(
            "A schedule's fees cannot be changed. End it and enter a new one.",
            code="fee_schedule_fixed",
            extra={"fields": sorted(unknown)},
        )
    schedule = get_schedule(schedule_id, lock=True)
    before = _snapshot(schedule)
    if "effective_to" in changes:
        end = changes["effective_to"]
        if end is not None and end < schedule.effective_from:
            raise _invalid("The last day cannot be before the first day.", "effective_to")
        schedule.effective_to = end
        _ensure_no_overlap(schedule)
    if "note" in changes:
        schedule.note = _text(changes["note"], 300, "note")
    schedule.save()
    after = _snapshot(schedule)
    if after != before:
        audit.record(
            action="pricing.fee_schedule_changed",
            target_type="payment_fee_schedule",
            target_id=schedule.id,
            actor=actor,
            before=before,
            after=after,
        )
    return schedule


def ways_of_paying():
    """The provider and method pairs a schedule may be entered for: everything recorded at
    the till, and what each provider available here takes."""
    till = [m for m in PaymentFeeSchedule.Method.values]
    ways = [{"provider": "", "name": "Recorded at the till", "methods": till}]
    for code, adapter in sorted(providers.registry().items()):
        methods = [m for m in till if m in adapter.channels or m in adapter.link_methods]
        ways.append({"provider": code, "name": adapter.name, "methods": methods})
    return ways


def is_stale(schedule, today=None):
    return (today or timezone.localdate()) - schedule.checked_on > STALE_AFTER


# ---------------------------------------------------------------- typed mix (doc 05 §9)


def estimate(*, amount, mix):
    """What a sale of `amount` costs in fees with a typed payment mix, and the price that
    would keep `amount` after fees. `mix`: [{"schedule": id or None, "share_percent": n}],
    shares adding up to 100; None means a way of paying with no fee (cash, by default).
    Nothing is saved."""
    currency = _currency()
    amount = validate_money(amount, currency, field="Amount")
    if not mix or len(mix) > MAX_MIX:
        raise _invalid(f"Give between 1 and {MAX_MIX} ways of paying.", "mix")
    lines, weights = [], []
    for i, part in enumerate(mix):
        share = share_percent(part.get("share_percent"), f"mix.{i}.share_percent")
        schedule = get_schedule(part["schedule"]) if part.get("schedule") else None
        weights.append((share / 100, schedule))
        fee = calc.fee(amount, schedule)
        lines.append(
            {
                "schedule": str(schedule.pk) if schedule else None,
                "share_percent": share,
                "fee": format_money(fee, currency),
                "fee_percent": _share(fee, amount),
            }
        )
    if sum(share for share, _ in weights) != 1:
        raise _invalid("The shares must add up to 100 %.", "mix")
    expected = sum((w * calc.raw_fee(amount, s) for w, s in weights), Decimal(0))
    expected = expected.quantize(calc.unit(), rounding=ROUND_HALF_UP)
    try:
        price = calc.gross_for_net(amount, weights)
    except ValueError as err:
        raise _invalid(str(err), "mix") from None
    return {
        "currency": currency,
        "amount": format_money(amount, currency),
        "lines": lines,
        "expected_fee": format_money(expected, currency),
        "expected_fee_percent": _share(expected, amount),
        "price_to_keep_amount": format_money(price, currency),
    }


def _share(fee, amount):
    if not amount:
        return None
    return str((fee * 100 / amount).quantize(Decimal("0.01")))
