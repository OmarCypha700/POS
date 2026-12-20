"""Push and pull (doc 06 §5, doc 11 §4.2).

Push guarantees:
- Each event is applied at most once: the idempotency key is stored with its result, and a
  repeated key returns that stored result ("duplicate") without touching anything.
- Each event is applied in its own transaction: one bad event never undoes the others.
- A rejected event is stored too, so retrying it gives the same answer.
"""

from django.conf import settings
from django.db import IntegrityError, transaction
from django.utils import timezone
from django.utils.dateparse import parse_datetime

from apps.audit import services as audit
from apps.cash_management import services as cash
from apps.catalogue.models import Barcode, Category, Product, Variant
from apps.customers import services as customers
from apps.customers.models import Customer
from apps.expenses import services as expenses
from apps.expenses.models import ExpenseCategory
from apps.inventory.models import BatchLevel, StockLevel
from apps.organisations import selectors as org_selectors
from apps.organisations import services as organisations
from apps.organisations.models import Tenant
from apps.platform_core.errors import ConflictError, DomainError
from apps.platform_core.ids import uuid7
from apps.platform_core.models import ChangeCounter
from apps.platform_core.money import format_money
from apps.platform_core.policy import check, scope_branch_ids
from apps.sales import services as sales

from .events import first_error, validator_for
from .models import ConflictRecord, DeviceSyncState, HeldEvent, InboxEvent, SyncBatch

MAX_MISSING_SEQS = 1000


class PushRefused(DomainError):
    """The whole batch is refused; the device keeps every event and retries later."""


# ---------------------------------------------------------------- device state


def device_state(device, *, lock=False):
    qs = DeviceSyncState.objects
    if lock:
        qs = qs.select_for_update()
    state, _ = qs.get_or_create(device=device)
    return state


def _record_seq(state, inbox):
    """Track the device's sequence numbers. Raises DomainError if this event's number was
    already used by a different event."""
    seq = inbox.device_seq
    missing = set(state.missing_seqs)
    if seq > state.highest_seq:
        gap = range(state.highest_seq + 1, seq)
        room = MAX_MISSING_SEQS - len(missing)
        if len(gap) > room:
            state.gap_overflow = True
        missing.update(list(gap)[: max(room, 0)])
        state.highest_seq = seq
    elif seq in missing:
        missing.discard(seq)
    elif not state.gap_overflow or _seq_received(inbox):
        # Below the highest and not listed as missing: used. Unless the list overflowed,
        # when a number that never arrived may not be on it (a move brings old sales in
        # after newer ones), so the inbox decides.
        raise DomainError(
            f"Sequence number {seq} was already used by another event from this device.",
            code="device_seq_reused",
        )
    state.missing_seqs = sorted(missing)
    state.save()


def _seq_received(inbox):
    """Whether another event from this device already came with this one's number."""
    same = InboxEvent.objects.filter(device=inbox.device_id, device_seq=inbox.device_seq)
    return same.exclude(pk=inbox.pk).exists()


# ---------------------------------------------------------------- push


def _refuse_frozen():
    raise PushRefused(
        "The business is being moved; your sales are kept on this device and will be sent "
        "automatically later.",
        code="tenant_write_frozen",
        status_code=423,
    )


def _frozen(device):
    """Is the business frozen for a move? Call inside the transaction that would write, so
    a freeze cannot slip in between (step 9.3)."""
    return organisations.status_for_write(device.tenant_id) == Tenant.Status.WRITE_FROZEN


def check_can_push(device, client_schema_version):
    if client_schema_version < settings.SYNC_MIN_CLIENT_SCHEMA:
        raise PushRefused(
            "This app version is too old to send sales. Update the app; your sales are kept.",
            code="client_upgrade_required",
            status_code=426,
            extra={"min_client_schema": settings.SYNC_MIN_CLIENT_SCHEMA},
        )


def push(
    *,
    device,
    membership,
    batch_id,
    client_schema_version,
    events,
    app_version="",
    accepts_held=False,
):
    """Apply a till's events. While the business is frozen for a move they are held instead,
    for a till that says it understands that answer (`accepts_held`); an older one is told
    to keep them, as before."""
    check_can_push(device, client_schema_version)
    received_at = timezone.now()

    def held():
        if not accepts_held:
            _refuse_frozen()
        results = [
            _hold(device=device, membership=membership, raw=raw, received_at=received_at)
            for raw in events
        ]
        answer = {"batch_id": str(batch_id), "server_time": received_at, "results": results}
        # Step 9.4: after the move the old server still holds, and says where to go.
        moved = organisations.moved_to(device.tenant_id)
        return {**answer, "moved_to": moved} if moved else answer

    with transaction.atomic():
        if _frozen(device):
            return held()  # nothing else is written: the business stays as it was
        state = device_state(device, lock=True)
        state.client_schema_version = client_schema_version
        state.last_push_at = received_at
        state.save()
        device.schema_version = client_schema_version
        if app_version:
            device.app_version = app_version
        device.save(update_fields=["schema_version", "app_version", "updated_at"])
        batch = SyncBatch.objects.create(
            device=device,
            client_batch_id=batch_id,
            received_at=received_at,
            event_count=len(events),
        )
    results = [
        _process_event(
            device=device,
            membership=membership,
            batch=batch,
            raw=raw,
            received_at=received_at,
            accepts_held=accepts_held,
        )
        for raw in events
    ]
    summary = {}
    for r in results:
        summary[r["status"]] = summary.get(r["status"], 0) + 1
    batch.summary = summary
    with transaction.atomic():
        if not _frozen(device):
            batch.save(update_fields=["summary", "updated_at"])
    return {"batch_id": str(batch_id), "server_time": received_at, "results": results}


def _base_result(raw):
    return {
        "event_id": raw.get("event_id"),
        "idempotency_key": raw.get("idempotency_key"),
    }


def _rejected(raw, code, detail):
    return {**_base_result(raw), "status": "rejected", "error_code": code, "error_detail": detail}


def _duplicate(existing):
    return {
        **existing.result,
        "status": "duplicate",
        "original_status": existing.status,
    }


def _refusal(raw):
    """(why this event can't be taken at all, when the till made it)."""
    validator = validator_for(raw.get("type"), raw.get("schema"))
    if validator is None:
        # Not stored: without a known schema the key may be unusable. Retrying gives the
        # same answer anyway.
        return (
            _rejected(
                raw,
                "unknown_event_type",
                f"Unknown event type/version {raw.get('type')!r} v{raw.get('schema')!r}.",
            ),
            None,
        )
    problem = first_error(validator, raw)
    device_created_at = parse_datetime(raw.get("device_created_at") or "")
    if problem is None and (device_created_at is None or device_created_at.tzinfo is None):
        problem = "device_created_at: must be an ISO 8601 date-time with a timezone"
    if problem is not None:
        return _rejected(raw, "invalid_event", problem), None
    return None, device_created_at


def _hold(*, device, membership, raw, received_at):
    """Keep one event for after the move. Safe to repeat: the key is kept once."""
    if not isinstance(raw, dict):
        return _rejected({}, "invalid_event", "Each event must be a JSON object.")
    key = raw.get("idempotency_key")
    if isinstance(key, str) and 8 <= len(key) <= 100:
        existing = InboxEvent.objects.filter(idempotency_key=key).first()
        if existing is not None:
            return _duplicate(existing)
        if HeldEvent.objects.filter(idempotency_key=key).exists():
            return {**_base_result(raw), "status": "held"}
    refused, _ = _refusal(raw)
    if refused is not None:
        return refused
    HeldEvent.objects.get_or_create(
        idempotency_key=key,
        defaults={
            "device": device,
            "membership": membership,
            "device_seq": raw["device_seq"],
            "raw": raw,
            "received_at": received_at,
        },
    )
    return {**_base_result(raw), "status": "held"}


def _process_event(*, device, membership, batch, raw, received_at, accepts_held=False):
    if not isinstance(raw, dict):
        return _rejected({}, "invalid_event", "Each event must be a JSON object.")
    key = raw.get("idempotency_key")
    if isinstance(key, str) and 8 <= len(key) <= 100:
        existing = InboxEvent.objects.filter(idempotency_key=key).first()
        if existing is not None:
            return _duplicate(existing)

    refused, device_created_at = _refusal(raw)
    if refused is not None:
        return refused

    try:
        with transaction.atomic():
            if _frozen(device):  # frozen since the batch began
                if not accepts_held:
                    _refuse_frozen()
                return _hold(device=device, membership=membership, raw=raw, received_at=received_at)
            inbox = InboxEvent.objects.create(
                device=device,
                membership=membership,
                batch=batch,
                idempotency_key=key,
                event_id=raw["event_id"],
                type=raw["type"],
                schema_version=raw["schema"],
                device_seq=raw["device_seq"],
                payload=raw["payload"],
                status=InboxEvent.Status.PROCESSING,
                received_at=received_at,
            )
            result = _apply(inbox, device, membership, raw, device_created_at, received_at)
            inbox.status = result["status"]
            inbox.error_code = result.get("error_code", "")
            inbox.error_detail = result.get("error_detail", "")
            inbox.result = result
            inbox.processed_at = timezone.now()
            inbox.save()
            return result
    except IntegrityError:
        # Another request stored the same key a moment ago.
        existing = InboxEvent.objects.filter(idempotency_key=key).first()
        if existing is not None:
            return _duplicate(existing)
        raise


def apply_held():
    """Apply what was held during a move, through the ordinary path and in the order it
    arrived, so each till's events keep their order. The business must be in scope and open.
    One that is refused becomes something for a manager to look at: the till has already been
    told the server has it. Safe to run again. Returns ({status: count}, [refused])."""
    waiting = list(
        HeldEvent.objects.select_for_update()
        .filter(applied_at__isnull=True)
        .order_by("received_at", "device_seq")
    )
    counts, rejected, batches = {}, [], {}
    for held in waiting:
        device = held.device
        if device.pk not in batches:
            batches[device.pk] = SyncBatch.objects.create(
                device=device,
                client_batch_id=uuid7(),
                received_at=timezone.now(),
                event_count=sum(1 for h in waiting if h.device_id == device.pk),
            )
        result = _process_event(
            device=device,
            membership=held.membership,
            batch=batches[device.pk],
            raw=held.raw,
            received_at=held.received_at,
        )
        held.applied_at, held.outcome = timezone.now(), result["status"]
        held.save(update_fields=["applied_at", "outcome", "updated_at"])
        counts[result["status"]] = counts.get(result["status"], 0) + 1
        if result["status"] == "rejected":
            refusal = {
                "event_type": held.raw.get("type"),
                "idempotency_key": held.idempotency_key,
                "error_code": result.get("error_code"),
                "error_detail": result.get("error_detail"),
            }
            rejected.append(refusal)
            ConflictRecord.objects.create(
                branch_id=_device_branch(device),
                type="held_event_rejected",
                severity="high",
                details=refusal,
            )
    return counts, rejected


def _apply(inbox, device, membership, raw, device_created_at, received_at):
    base = _base_result(raw)
    try:
        with transaction.atomic():
            _record_seq(device_state(device, lock=True), inbox)
    except DomainError as exc:
        return {**base, "status": "rejected", "error_code": exc.code, "error_detail": str(exc)}
    handler = HANDLERS[raw["type"]]
    try:
        with transaction.atomic():
            extra, issues, branch_id, sale_id = handler(
                device=device,
                membership=membership,
                raw=raw,
                device_created_at=device_created_at,
                received_at=received_at,
                inbox=inbox,
            )
            conflicts = [
                ConflictRecord.objects.create(
                    branch_id=branch_id,
                    type=issue["type"],
                    severity=issue["severity"],
                    inbox_event=inbox,
                    sale_id=sale_id,
                    variant_id=issue["details"].get("variant_id"),
                    details=issue["details"],
                )
                for issue in issues
            ]
    except DomainError as exc:
        return {**base, "status": "rejected", "error_code": exc.code, "error_detail": str(exc)}
    return {
        **base,
        "status": "accepted_with_conflict" if conflicts else "accepted",
        **extra,
        "conflicts": [{"id": str(c.id), "type": c.type, "severity": c.severity} for c in conflicts],
    }


def _shift_for(data, device):
    """The shift a record names (step 4.1): (shift id or None, issues)."""
    shift_id, issue = cash.resolve_shift(data.get("shift_id"), device=device)
    return shift_id, [issue] if issue else []


def _apply_sale(*, device, membership, raw, device_created_at, received_at, inbox):
    shift_id, shift_issues = _shift_for(raw["payload"]["sale"], device)
    sale, issues = sales.record_completed_sale(
        device=device,
        membership=membership,
        sale=raw["payload"]["sale"],
        device_seq=raw["device_seq"],
        device_created_at=device_created_at,
        received_at=received_at,
        inbox_event_id=inbox.id,
        shift_id=shift_id,
    )
    issues = [*issues, *shift_issues]
    extra = {
        "sale_id": str(sale.id),
        "receipt_no": sale.receipt_no,
        "server_total": format_money(sale.total, sale.currency),
    }
    if sale.customer_version is not None:
        extra["customer_id"] = str(sale.customer_id)
        extra["customer_version"] = sale.customer_version
    return extra, issues, sale.branch_id, sale.id


def _device_branch(device):
    return device.register.branch_id if device.register_id else None


def _permission_issue(membership, action):
    return {
        "type": "permission_changed",
        "severity": "high",
        "details": {"membership_id": str(membership.id), "action": action},
    }


def _apply_customer_created(*, device, membership, raw, device_created_at, received_at, inbox):
    data = raw["payload"]["customer"]
    customer, issues = customers.create_customer(
        actor=membership,
        customer_id=data["id"],
        name=data["name"],
        phone=data.get("phone"),
        credit_limit=data.get("credit_limit"),
        device=device,
    )
    if not check(membership, "customers.customer.create"):
        issues.append(_permission_issue(membership, "customer.created"))
    extra = {"customer_id": str(customer.id), "customer_version": customer.server_version}
    return extra, issues, _device_branch(device), None


def _apply_payment(*, device, membership, raw, device_created_at, received_at, inbox):
    data = raw["payload"]["payment"]
    register = None
    if data.get("register_id"):
        register = org_selectors.get_register(data["register_id"])
        if register is None:
            raise DomainError("Unknown register.", code="unknown_register")
    taker, seller_issue = sales.resolve_seller(
        device=device,
        sender=membership,
        claimed_id=data["recorded_by_membership_id"],
        sold_at=device_created_at,
    )
    shift_id, shift_issues = _shift_for(data, device)
    entry, issues = customers.record_payment(
        payment=data,
        actor=taker,
        device=device,
        register=register,
        occurred_at=device_created_at,
        shift_id=shift_id,
    )
    issues.extend(shift_issues)
    if seller_issue:
        issues.append(seller_issue)
    if not check(
        taker,
        "customers.payment.record",
        branch_id=register.branch_id if register else None,
        register_id=register.id if register else None,
    ):
        issues.append(_permission_issue(taker, "customer.payment_recorded"))
    extra = {
        "payment_id": str(data["id"]),
        "customer_id": str(entry.customer_id),
        "customer_version": entry.customer.server_version,
    }
    return extra, issues, entry.branch_id or _device_branch(device), None


def _apply_expense(*, device, membership, raw, device_created_at, received_at, inbox):
    data = raw["payload"]["expense"]
    register = None
    if data.get("register_id"):
        register = org_selectors.get_register(data["register_id"])
        if register is None:
            raise DomainError("Unknown register.", code="unknown_register")
    recorder, recorder_issue = sales.resolve_seller(
        device=device,
        sender=membership,
        claimed_id=data["recorded_by_membership_id"],
        sold_at=device_created_at,
    )
    branch_id = register.branch_id if register else _device_branch(device)
    shift_id, shift_issues = _shift_for(data, device)
    expense, issues = expenses.record_expense(
        expense=data,
        actor=recorder,
        device=device,
        register=register,
        branch_id=branch_id,
        occurred_at=device_created_at,
        shift_id=shift_id,
    )
    issues.extend(shift_issues)
    if recorder_issue:
        issues.append(recorder_issue)
    if not check(
        recorder,
        "expenses.expense.record",
        branch_id=branch_id,
        register_id=register.id if register else None,
    ):
        issues.append(_permission_issue(recorder, "expense.recorded"))
    return {"expense_id": str(expense.id)}, issues, branch_id, None


def _shift_actor(device, membership, claimed_id, when, action, branch_id, register_id):
    """Who did it (ADR-050), plus a flag if they lacked the shift permission at the time."""
    actor, actor_issue = sales.resolve_seller(
        device=device, sender=membership, claimed_id=claimed_id, sold_at=when
    )
    issues = [actor_issue] if actor_issue else []
    if not check(
        actor, "cash_management.shift.operate", branch_id=branch_id, register_id=register_id
    ):
        issues.append(_permission_issue(actor, action))
    return actor, issues


def _apply_shift_opened(*, device, membership, raw, device_created_at, received_at, inbox):
    data = raw["payload"]["shift"]
    register = org_selectors.get_register(data["register_id"])
    actor, actor_issues = _shift_actor(
        device,
        membership,
        data["opened_by_membership_id"],
        device_created_at,
        "shift.opened",
        register.branch_id if register else None,
        register.id if register else None,
    )
    shift, issues = cash.open_shift(
        shift=data, actor=actor, device=device, occurred_at=device_created_at
    )
    return {"shift_id": str(shift.id)}, [*issues, *actor_issues], shift.branch_id, None


def _apply_cash_movement(*, device, membership, raw, device_created_at, received_at, inbox):
    data = raw["payload"]["movement"]
    shift = cash.get_shift(data["shift_id"])
    actor, actor_issues = _shift_actor(
        device,
        membership,
        data["recorded_by_membership_id"],
        device_created_at,
        "cash.movement_recorded",
        shift.branch_id,
        shift.register_id,
    )
    movement, issues = cash.record_movement(
        movement=data, actor=actor, device=device, occurred_at=device_created_at
    )
    return {"movement_id": str(movement.id)}, [*issues, *actor_issues], shift.branch_id, None


# Step 7.5: a cash-sale opening is part of selling; a no-sale opening needs its own permission.
DRAWER_PERMISSION = {"no_sale": "cash_management.drawer.open", "cash_sale": "sales.sale.create"}


def _apply_drawer_opened(*, device, membership, raw, device_created_at, received_at, inbox):
    data = raw["payload"]["opening"]
    register = org_selectors.get_register(data["register_id"])
    if register is None:
        raise DomainError("Unknown register.", code="unknown_register")
    actor, actor_issue = sales.resolve_seller(
        device=device,
        sender=membership,
        claimed_id=data["opened_by_membership_id"],
        sold_at=device_created_at,
    )
    issues = [actor_issue] if actor_issue else []
    opening, opening_issues = cash.record_drawer_opening(
        opening=data, actor=actor, device=device, register=register, occurred_at=device_created_at
    )
    issues.extend(opening_issues)
    code = DRAWER_PERMISSION[opening.reason]
    if not check(actor, code, branch_id=register.branch_id, register_id=register.id):
        issues.append(_permission_issue(actor, "drawer.opened"))
    return {"opening_id": str(opening.id)}, issues, register.branch_id, None


def _apply_shift_closed(*, device, membership, raw, device_created_at, received_at, inbox):
    data = raw["payload"]["close"]
    shift = cash.get_shift(data["shift_id"])
    actor, actor_issues = _shift_actor(
        device,
        membership,
        data["closed_by_membership_id"],
        device_created_at,
        "shift.closed",
        shift.branch_id,
        shift.register_id,
    )
    shift, issues = cash.close_shift(
        close=data, actor=actor, device=device, occurred_at=device_created_at
    )
    currency = shift.currency
    extra = {
        "shift_id": str(shift.id),
        "expected_cash": format_money(shift.expected_cash, currency),
        "counted_cash": format_money(shift.counted_cash, currency),
        "difference": format_money(shift.difference, currency),
    }
    return extra, [*issues, *actor_issues], shift.branch_id, None


def _apply_reversal(kind, key):
    def handler(*, device, membership, raw, device_created_at, received_at, inbox):
        data = raw["payload"][key]
        shift_id, shift_issues = _shift_for(data, device)
        reversal, issues = sales.record_reversal(
            kind=kind,
            device=device,
            membership=membership,
            data=data,
            device_seq=raw["device_seq"],
            device_created_at=device_created_at,
            received_at=received_at,
            inbox_event_id=inbox.id,
            shift_id=shift_id,
        )
        extra = {
            "reversal_id": str(reversal.id),
            "sale_id": str(reversal.sale_id),
            "refund_total": format_money(reversal.refund_total, reversal.currency),
        }
        if reversal.customer_version is not None:
            extra["customer_id"] = str(reversal.sale.customer_id)
            extra["customer_version"] = reversal.customer_version
        return extra, [*issues, *shift_issues], reversal.branch_id, reversal.sale_id

    return handler


HANDLERS = {
    "sale.completed": _apply_sale,
    "customer.created": _apply_customer_created,
    "customer.payment_recorded": _apply_payment,
    "expense.recorded": _apply_expense,
    "shift.opened": _apply_shift_opened,
    "cash.movement_recorded": _apply_cash_movement,
    "shift.closed": _apply_shift_closed,
    "sale.voided": _apply_reversal("void", "void"),
    "sale.returned": _apply_reversal("return", "return"),
    "drawer.opened": _apply_drawer_opened,
}

# The permission each till event is checked against when it arrives (doc 19 §5.1). An event
# from someone who lacks it is still accepted, never lost, and flagged `permission_changed`
# for a manager (sales and refunds happened at the till). The first code is the main one;
# later ones apply only to part of an event (a credit sale). The permission matrix
# (contracts/permission-matrix.json) is generated from this; a test keeps it in step with
# HANDLERS and with the checks above.
EVENT_PERMISSIONS = {
    "sale.completed": ["sales.sale.create", "sales.credit.give"],
    "customer.created": ["customers.customer.create"],
    "customer.payment_recorded": ["customers.payment.record"],
    "expense.recorded": ["expenses.expense.record"],
    "shift.opened": ["cash_management.shift.operate"],
    "cash.movement_recorded": ["cash_management.shift.operate"],
    "shift.closed": ["cash_management.shift.operate"],
    "sale.voided": ["sales.return.create"],
    "sale.returned": ["sales.return.create"],
    # The main code is for a no-sale opening; one with a cash sale is checked against selling.
    "drawer.opened": ["cash_management.drawer.open", "sales.sale.create"],
}


# ---------------------------------------------------------------- pull


def current_cursor():
    counter = ChangeCounter.objects.filter(pk=1).first()
    return counter.value if counter else 0


def _stock_branches(membership):
    """The branches whose stock a member may view. None = all; empty set = none."""
    if not check(membership, "inventory.stock.view"):
        return set()
    return scope_branch_ids(membership, "inventory.stock.view")


def _serialize_product(p):
    return {
        "id": str(p.id),
        "name": p.name,
        "description": p.description,
        "unit": p.unit,
        "track_stock": p.track_stock,
        "track_batches": p.track_batches,
        "is_active": p.is_active,
        "category_id": str(p.category_id) if p.category_id else None,
        "server_version": p.server_version,
    }


def _serialize_customer(c):
    return {
        "id": str(c.id),
        "name": c.name,
        "phone": c.phone,
        "credit_limit": str(c.credit_limit) if c.credit_limit is not None else None,
        "is_active": c.is_active,
        "balance": str(c.balance),
        "details_version": c.details_version,
        "server_version": c.server_version,
    }


def _serialize_expense_category(c):
    return {
        "id": str(c.id),
        "name": c.name,
        "sort_order": c.sort_order,
        "is_active": c.is_active,
        "server_version": c.server_version,
    }


def _serialize_category(c):
    return {
        "id": str(c.id),
        "name": c.name,
        "sort_order": c.sort_order,
        "is_active": c.is_active,
        "server_version": c.server_version,
    }


def _serialize_variant(v, show_cost):
    price = v.current_price
    return {
        "id": str(v.id),
        "product_id": str(v.product_id),
        "name": v.name,
        "sku": v.sku,
        "is_default": v.is_default,
        "sort_order": v.sort_order,
        "is_active": v.is_active,
        "price": str(price.amount) if price else None,
        "price_version_id": str(price.id) if price else None,
        "currency": price.currency if price else None,
        "cost_price": str(v.cost_price) if show_cost and v.cost_price is not None else None,
        "server_version": v.server_version,
    }


def _serialize_barcode(b):
    return {
        "id": str(b.id),
        "variant_id": str(b.variant_id),
        "code": b.code,
        "is_active": b.is_active,
        "server_version": b.server_version,
    }


def _serialize_stock(s):
    return {
        "id": str(s.id),
        "variant_id": str(s.variant_id),
        "branch_id": str(s.branch_id),
        "on_hand": str(s.on_hand),
        "server_version": s.server_version,
    }


def _serialize_batch_level(level):
    """A batch's number and date never change, so they travel with its quantity."""
    return {
        "id": str(level.id),
        "batch_id": str(level.batch_id),
        "number": level.batch.number,
        "expiry_date": level.batch.expiry_date.isoformat(),
        "variant_id": str(level.batch.variant_id),
        "branch_id": str(level.branch_id),
        "on_hand": str(level.on_hand),
        "server_version": level.server_version,
    }


def _pull_scope(device, membership):
    """What this device is sent, and a name for that choice. A till is shared, so what it
    downloads depends on the till and never on who is signed in: no cost prices, every
    customer, its own branch's stock. Another device gets what the person may see.

    The name matters because one cursor covers everything: rows left out are skipped for
    good, so a device whose scope changes has to download again."""
    if device.register_id:
        branch_id = device.register.branch_id
        return f"till:{branch_id}", False, True, {branch_id}
    show_cost = check(membership, "catalogue.cost.view")
    show_customers = check(membership, "customers.customer.view")
    branches = _stock_branches(membership)
    stock = "all" if branches is None else ",".join(sorted(str(b) for b in branches))
    scope = f"member:{int(show_cost)}:{int(show_customers)}:{stock}"
    return scope, show_cost, show_customers, branches


def pull(*, device, membership, cursor, limit, scope=None):
    """Changes with server_version > cursor, oldest first, at most `limit` in total.
    Returns the next cursor and whether more remain."""
    # Read the head FIRST and only return rows up to it. A change committed while this pull
    # runs gets a number above `head`, so the next pull still sees it. (Correct on SQLite,
    # where writes are serialised; PostgreSQL needs the safe-watermark rule, ADR-049.)
    head = current_cursor()
    if cursor > head:
        # The device has seen numbers this server never issued (database restored or reset).
        raise ConflictError(
            "This device's copy is ahead of the server. Download everything again.",
            code="resync_required",
            extra={"server_cursor": head},
        )
    current_scope, show_cost, show_customers, branches = _pull_scope(device, membership)
    if scope and scope != current_scope:
        raise ConflictError(
            "What this device may hold has changed. Download everything again.",
            code="resync_required",
            extra={"server_cursor": head},
        )
    window = {"server_version__gt": cursor, "server_version__lte": head}
    stock_qs = StockLevel.objects.filter(**window)
    if branches is not None:
        stock_qs = stock_qs.filter(branch_id__in=branches)
    # Sent whether or not the module is on: rows skipped now would never be sent again.
    batch_qs = BatchLevel.objects.select_related("batch").filter(**window)
    if branches is not None:
        batch_qs = batch_qs.filter(branch_id__in=branches)

    customer_qs = Customer.objects.filter(**window) if show_customers else Customer.objects.none()
    sources = [
        ("customers", customer_qs, _serialize_customer),
        ("categories", Category.objects.filter(**window), _serialize_category),
        (
            "expense_categories",
            ExpenseCategory.objects.filter(**window),
            _serialize_expense_category,
        ),
        ("products", Product.objects.filter(**window), _serialize_product),
        (
            "variants",
            Variant.objects.select_related("current_price").filter(**window),
            lambda v: _serialize_variant(v, show_cost),
        ),
        ("barcodes", Barcode.objects.filter(**window), _serialize_barcode),
        ("stock_levels", stock_qs, _serialize_stock),
        ("batch_levels", batch_qs, _serialize_batch_level),
    ]
    candidates = []
    for name, qs, serialize in sources:
        for obj in qs.order_by("server_version")[: limit + 1]:
            candidates.append((obj.server_version, name, serialize(obj)))
    candidates.sort(key=lambda c: c[0])
    taken, has_more = candidates[:limit], len(candidates) > limit

    changes = {name: [] for name, _, _ in sources}
    for _version, name, item in taken:
        changes[name].append(item)
    next_cursor = taken[-1][0] if taken else cursor
    if not has_more:
        # Everything up to `head` that this device may see has been sent; skip ahead so the
        # next pull does not rescan rows it cannot see (e.g. other branches' stock).
        next_cursor = max(next_cursor, head)

    with transaction.atomic():
        state = device_state(device, lock=True)
        state.last_pull_at = timezone.now()
        state.last_pull_cursor = next_cursor
        state.save()
    return {
        "cursor": next_cursor,
        "scope": current_scope,
        "has_more": has_more,
        "server_time": timezone.now(),
        "changes": changes,
    }


def bootstrap(*, device, membership):
    """Full snapshot for a new or recovering device: everything from cursor 0."""
    return pull(device=device, membership=membership, cursor=0, limit=10**9)


def status(*, device):
    state = device_state(device)
    return {
        "device_id": str(device.id),
        "highest_seq": state.highest_seq,
        "missing_seqs": state.missing_seqs,
        "gap_overflow": state.gap_overflow,
        "last_push_at": state.last_push_at,
        "last_pull_at": state.last_pull_at,
        "last_pull_cursor": state.last_pull_cursor,
        "server_cursor": current_cursor(),
        "min_client_schema": settings.SYNC_MIN_CLIENT_SCHEMA,
        "open_conflicts": ConflictRecord.objects.filter(
            inbox_event__device=device, status=ConflictRecord.Status.OPEN
        ).count(),
    }


# ---------------------------------------------------------------- conflicts


@transaction.atomic
def close_conflict(conflict, *, actor, status, note=""):
    if conflict.status != ConflictRecord.Status.OPEN:
        raise ConflictError("This item has already been closed.", code="conflict_already_closed")
    conflict.status = status
    conflict.resolution_note = note
    conflict.resolved_by_membership_id = actor.pk
    conflict.resolved_at = timezone.now()
    conflict.save()
    audit.record(
        action=f"conflict.{status}",
        target_type="conflict",
        target_id=conflict.id,
        actor=actor,
        branch=conflict.branch_id,
        after={"type": conflict.type, "sale_id": str(conflict.sale_id), "note": note},
    )
    return conflict
