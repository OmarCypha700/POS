"""Shift commands (step 4.1, doc 16 §4.3).

Like sales, what a till records is never refused for a business-rule reason: two open
shifts on one till, a movement on a closed shift or a cash difference become flags for a
manager. Only a malformed or contradictory event (wrong currency, id already used, unknown
shift or till, closing a shift twice) is rejected.
"""

from django.db import transaction
from django.utils import timezone

from apps.audit import services as audit
from apps.customers import selectors as customers
from apps.expenses import selectors as expenses
from apps.organisations import selectors as org_selectors
from apps.organisations import services as orgs
from apps.platform_core.errors import DomainError
from apps.platform_core.models import taken_anywhere
from apps.platform_core.money import format_money, validate_money
from apps.sales import selectors as sales

from . import calc
from .models import CashMovement, DrawerOpening, Shift


def _issue(kind, severity, **details):
    return {"type": kind, "severity": severity, "details": details}


def _currency(claimed):
    currency = orgs.primary_organisation().currency
    if claimed != currency:
        raise DomainError(
            f"Currency {claimed} differs from the business currency {currency}.",
            code="currency_mismatch",
        )
    return currency


def get_shift(shift_id, *, lock=False):
    qs = Shift.objects.select_for_update() if lock else Shift.objects
    shift = qs.filter(pk=shift_id).first()
    if shift is None:
        raise DomainError("Unknown shift.", code="unknown_shift")
    return shift


# ---------------------------------------------------------------- linking records


def resolve_shift(shift_id, *, device):
    """The shift a sale, debt payment or expense says it belongs to. Returns (shift id or
    None, issue or None). A shift this server does not know, or one opened on another
    device, is not linked: the record is kept and a manager is told."""
    if not shift_id:
        return None, None
    shift = Shift.objects.filter(pk=shift_id).first()
    if shift is None or shift.device_id != device.id:
        return None, _issue("unknown_shift", "info", shift_id=str(shift_id))
    if shift.status == Shift.Status.CLOSED:
        # Cannot happen when the till sends in order; kept and flagged if it ever does.
        return shift.id, _issue("shift_already_closed", "warning", shift_id=str(shift.id))
    return shift.id, None


# ---------------------------------------------------------------- figures


def shift_figures(shift):
    """The cash-expected breakdown for a shift, from what the server has now."""
    return calc.expected_cash(
        currency=shift.currency,
        opening_float=shift.opening_float,
        sales=sales.sales_for_shift(shift.id),
        payments=customers.payments_for_shift(shift.id),
        expenses=expenses.expenses_for_shift(shift.id),
        movements=[{"kind": m.kind, "amount": m.amount} for m in shift.movements.all()],
        refunds=sales.refunds_for_shift(shift.id),
    )


# ---------------------------------------------------------------- commands


@transaction.atomic
def open_shift(*, shift, actor, device, occurred_at):
    """Record a `shift.opened` payload. Returns (Shift, issues)."""
    currency = _currency(shift["currency"])
    if taken_anywhere(Shift, pk=shift["id"]):
        raise DomainError("A different event already opened this shift.", code="shift_id_conflict")
    register = org_selectors.get_register(shift["register_id"])
    if register is None:
        raise DomainError("Unknown register.", code="unknown_register")
    opening_float = validate_money(shift["opening_float"], currency, field="Opening float")
    if opening_float < 0:
        raise DomainError("The float cannot be negative.", code="invalid_amount")

    issues = []
    other = (
        Shift.objects.select_for_update()
        .filter(register=register, status=Shift.Status.OPEN)
        .exclude(pk=shift["id"])
        .first()
    )
    if other is not None:
        issues.append(
            _issue(
                "shift_overlap",
                "warning",
                shift_id=str(shift["id"]),
                other_shift_id=str(other.id),
                register=register.code,
            )
        )
    record = Shift.objects.create(
        id=shift["id"],
        branch_id=register.branch_id,
        register=register,
        device=device,
        currency=currency,
        opened_by=actor,
        opening_float=opening_float,
        opened_at=occurred_at,
        open_recorded_at=timezone.now(),
    )
    audit.record(
        action="shift.opened",
        target_type="shift",
        target_id=record.id,
        actor=actor,
        device=device,
        branch=record.branch_id,
        after={"register": register.code, "opening_float": format_money(opening_float, currency)},
    )
    return record, issues


@transaction.atomic
def record_movement(*, movement, actor, device, occurred_at):
    """Record a `cash.movement_recorded` payload. Returns (CashMovement, issues)."""
    currency = _currency(movement["currency"])
    if taken_anywhere(CashMovement, pk=movement["id"]):
        raise DomainError(
            "A different event already recorded this cash movement.", code="movement_id_conflict"
        )
    if movement["kind"] not in CashMovement.Kind.values:
        raise DomainError(f"Unknown kind {movement['kind']}.", code="invalid_kind")
    shift = get_shift(movement["shift_id"], lock=True)
    amount = validate_money(movement["amount"], currency, field="Amount")
    if amount <= 0:
        raise DomainError("The amount must be more than zero.", code="invalid_amount")

    issues = []
    if shift.status == Shift.Status.CLOSED:
        issues.append(_issue("shift_already_closed", "warning", shift_id=str(shift.id)))
    record = CashMovement.objects.create(
        id=movement["id"],
        shift=shift,
        kind=movement["kind"],
        amount=amount,
        currency=currency,
        reason=(movement.get("reason") or "").strip(),
        membership=actor,
        device=device,
        occurred_at=occurred_at,
        recorded_at=timezone.now(),
    )
    audit.record(
        action="cash.movement_recorded",
        target_type="shift",
        target_id=shift.id,
        actor=actor,
        device=device,
        branch=shift.branch_id,
        after={
            "movement_id": str(record.id),
            "kind": record.kind,
            "amount": format_money(amount, currency),
            "reason": record.reason,
        },
    )
    return record, issues


@transaction.atomic
def record_drawer_opening(*, opening, actor, device, register, occurred_at):
    """Record a `drawer.opened` payload (step 7.5). Returns (DrawerOpening, issues). Never
    refused for a business reason: the drawer was opened, so it is kept."""
    if taken_anywhere(DrawerOpening, pk=opening["id"]):
        raise DomainError(
            "A different event already recorded this drawer opening.", code="opening_id_conflict"
        )
    if opening["reason"] not in DrawerOpening.Reason.values:
        raise DomainError(f"Unknown reason {opening['reason']}.", code="invalid_reason")
    shift_id, issue = resolve_shift(opening.get("shift_id"), device=device)
    issues = [issue] if issue else []
    # Step 7.7: the sale is linked only if this business has it (the till's id is a claim; a
    # sale the server refused, or another business's id, is not linked).
    sale_id = opening.get("sale_id")
    sale_unknown = bool(sale_id) and not sales.sale_exists(sale_id)
    if sale_unknown:
        sale_id = None
    record = DrawerOpening.objects.create(
        id=opening["id"],
        branch_id=register.branch_id,
        register=register,
        shift_id=shift_id,
        reason=opening["reason"],
        sale_id=sale_id,
        note=(opening.get("note") or "").strip(),
        membership=actor,
        device=device,
        occurred_at=occurred_at,
        recorded_at=timezone.now(),
    )
    after = {"opening_id": str(record.id), "reason": record.reason, "note": record.note}
    if shift_id:
        after["shift_id"] = str(shift_id)
    if record.sale_id:
        after["sale_id"] = str(record.sale_id)
    if sale_unknown:
        after["sale_not_found"] = True
    audit.record(
        action="drawer.opened",
        target_type="register",
        target_id=register.id,
        actor=actor,
        device=device,
        branch=register.branch_id,
        after=after,
    )
    return record, issues


@transaction.atomic
def close_shift(*, close, actor, device, occurred_at):
    """Record a `shift.closed` payload. Returns (Shift, issues). The server works out the
    cash expected from what it has; the difference is recorded and audited."""
    currency = _currency(close["currency"])
    shift = get_shift(close["shift_id"], lock=True)
    if shift.status == Shift.Status.CLOSED:
        raise DomainError("This shift is already closed.", code="shift_already_closed")
    counted = validate_money(close["counted_cash"], currency, field="Counted cash")
    if counted < 0:
        raise DomainError("Counted cash cannot be negative.", code="invalid_amount")
    client_expected = validate_money(
        close["expected_cash"], currency, field="Expected cash", allow_negative=True
    )

    figures = shift_figures(shift)
    expected = validate_money(
        figures["expected"], currency, field="Expected cash", allow_negative=True
    )
    diff = validate_money(
        calc.difference(currency=currency, counted=counted, expected=expected),
        currency,
        field="Difference",
        allow_negative=True,
    )
    shift.status = Shift.Status.CLOSED
    shift.closed_by = actor
    shift.closed_at = occurred_at
    shift.close_recorded_at = timezone.now()
    shift.counted_cash = counted
    shift.expected_cash = expected
    shift.client_expected_cash = client_expected
    shift.difference = diff
    shift.breakdown = figures
    shift.close_note = (close.get("note") or "").strip()
    shift.save()

    issues = []
    if client_expected != expected:
        issues.append(
            _issue(
                "shift_total_mismatch",
                "warning",
                shift_id=str(shift.id),
                till_expected=format_money(client_expected, currency),
                server_expected=format_money(expected, currency),
            )
        )
    if diff != 0:
        issues.append(
            _issue(
                "cash_difference",
                "warning" if diff < 0 else "info",
                shift_id=str(shift.id),
                register=shift.register.code,
                expected=format_money(expected, currency),
                counted=format_money(counted, currency),
                difference=format_money(diff, currency),
            )
        )
    audit.record(
        action="shift.closed",
        target_type="shift",
        target_id=shift.id,
        actor=actor,
        device=device,
        branch=shift.branch_id,
        before={"status": "open", "expected_cash": format_money(expected, currency)},
        after={
            "status": "closed",
            "counted_cash": format_money(counted, currency),
            "expected_cash": format_money(expected, currency),
            "difference": format_money(diff, currency),
            "note": shift.close_note,
        },
    )
    return shift, issues
