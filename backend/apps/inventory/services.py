"""Stock movements. All stock changes go through record_movement(), which appends to the
ledger and updates the branch stock level in the same transaction."""

import uuid
from datetime import timedelta
from decimal import ROUND_HALF_UP, Decimal
from zoneinfo import ZoneInfo

from django.db import transaction
from django.db.models import Sum
from django.utils import timezone

from apps.approvals import services as approvals
from apps.audit import services as audit
from apps.catalogue.models import Variant
from apps.organisations import modules
from apps.organisations import services as orgs
from apps.platform_core.errors import ConflictError, DomainError, PermissionDeniedError
from apps.platform_core.models import hold_change_counter, next_change_seq
from apps.platform_core.money import minor_units, validate_quantity
from apps.platform_core.numbering import create_numbered
from apps.platform_core.policy import check, scope_branch_ids

from .models import (
    Batch,
    BatchLevel,
    StockLevel,
    StockMovement,
    Stocktake,
    StocktakeLine,
    StockTransfer,
    StockTransferLine,
)

STOCK_ADJUST = "inventory.stock.adjust"
TRANSFER_SEND = "inventory.transfer.send"
TRANSFER_RECEIVE = "inventory.transfer.receive"


@transaction.atomic
def record_movement(
    *,
    variant,
    branch,
    qty_delta,
    reason,
    actor=None,
    source_type="",
    source_id=None,
    unit_cost=None,
    note="",
    occurred_at=None,
    batch=None,
):
    """Append a movement and update the level. Stock may go negative: offline sales cannot
    be refused (doc 06 §7); the sales module raises a negative_stock conflict instead."""
    qty_delta = validate_quantity(qty_delta, allow_zero=False)
    hold_change_counter()  # counter before stock level, always: no lock-order deadlock
    level, _ = StockLevel.objects.select_for_update().get_or_create(
        variant=variant, branch=branch, defaults={"on_hand": Decimal("0")}
    )
    level.on_hand = level.on_hand + qty_delta
    level.save()
    if batch is not None:  # lock order: counter, stock level, batch level
        if batch.variant_id != variant.id:
            raise ValueError("The batch belongs to another product.")
        held, _ = BatchLevel.objects.select_for_update().get_or_create(
            batch=batch, branch=branch, defaults={"on_hand": Decimal("0")}
        )
        held.on_hand = held.on_hand + qty_delta
        held.save()
    movement = StockMovement.objects.create(
        variant=variant,
        branch=branch,
        qty_delta=qty_delta,
        reason=reason,
        batch=batch,
        source_type=source_type,
        source_id=source_id,
        unit_cost=unit_cost,
        note=note,
        actor_membership_id=getattr(actor, "pk", actor),
        occurred_at=occurred_at or timezone.now(),
        balance_after=level.on_hand,
        seq=next_change_seq(),
    )
    return movement, level


def on_hand(variant, branch):
    level = StockLevel.objects.filter(variant=variant, branch=branch).first()
    return level.on_hand if level else Decimal("0")


# Step 4.6: why stock was adjusted by hand. Some reasons only go one way.
ADJUST_REASONS = {
    StockMovement.Reason.ADJUSTMENT: None,  # either way (the reason before 4.6)
    StockMovement.Reason.CORRECTION: None,
    StockMovement.Reason.DAMAGED: -1,
    StockMovement.Reason.EXPIRED: -1,
    StockMovement.Reason.THEFT: -1,
    StockMovement.Reason.FOUND: 1,
}


@transaction.atomic
def adjust_stock(
    *,
    actor,
    variant,
    branch,
    quantity_change=None,
    counted_quantity=None,
    note="",
    reason=StockMovement.Reason.ADJUSTMENT,
    batch=None,
):
    """Manual adjustment by a change (+/-) or by a physical count, with a reason."""
    if reason not in ADJUST_REASONS:
        raise DomainError("Choose a reason for the adjustment.", code="invalid_reason")
    if (quantity_change is None) == (counted_quantity is None):
        raise DomainError(
            "Give either quantity_change or counted_quantity.", code="validation_error"
        )
    if not variant.product.track_stock:
        raise DomainError("This product does not track stock.", code="stock_not_tracked")
    current = on_hand(variant, branch)
    batch = _batch_of(variant, batch)
    by_batch = batched(variant)
    if by_batch:
        hold_change_counter()  # the batch is read under the lock movements take
    # What a count is compared with: the batch counted, not the whole product.
    before = batch_level(variant, branch, batch) if by_batch else current
    if counted_quantity is not None:
        counted = validate_quantity(
            counted_quantity, field="Counted quantity", allow_negative=False
        )
        delta = counted - before
    else:
        delta = validate_quantity(quantity_change, field="Quantity change", allow_zero=False)
        if by_batch and delta < 0:
            _require_held(variant, branch, batch, -delta)
    # A first count of none moves nothing, but is worth keeping: without a level the till
    # cannot tell an empty shelf from one never counted.
    if delta == 0 and not StockLevel.objects.filter(variant=variant, branch=branch).exists():
        hold_change_counter()  # counter before stock level, as in record_movement
        level = StockLevel.objects.create(variant=variant, branch=branch, on_hand=Decimal("0"))
        audit.record(
            action="stock.opening_set",
            target_type="variant",
            target_id=variant.id,
            actor=actor,
            branch=branch,
            after={"on_hand": str(level.on_hand)},
            reason=note,
        )
        return None, level
    if delta == 0:
        raise DomainError(
            "The count matches the recorded stock; nothing to adjust.", code="no_change"
        )
    direction = ADJUST_REASONS[reason]
    if direction is not None and (delta > 0) != (direction > 0):
        raise DomainError(
            f"{StockMovement.Reason(reason).label} can only "
            f"{'add' if direction > 0 else 'remove'} stock.",
            code="reason_direction",
        )
    # The first entry for a product at a branch is its opening stock, unless a reason says
    # otherwise.
    first_entry = not StockMovement.objects.filter(variant=variant, branch=branch).exists()
    if first_entry and reason == StockMovement.Reason.ADJUSTMENT:
        reason = StockMovement.Reason.OPENING
    movement, level = record_movement(
        variant=variant,
        branch=branch,
        qty_delta=delta,
        reason=reason,
        actor=actor,
        unit_cost=variant.cost_price,
        note=note,
        batch=batch,
    )
    audit.record(
        action="stock.adjusted",
        target_type="variant",
        target_id=variant.id,
        actor=actor,
        branch=branch,
        before={"on_hand": str(current)},
        after={
            "on_hand": str(level.on_hand),
            "change": str(delta),
            "reason": str(reason),
            **({"batch": batch.number} if batch else {}),
        },
        reason=note,
    )
    return movement, level


@transaction.atomic
def set_opening_stock(*, actor, variant, branch, quantity):
    quantity = validate_quantity(quantity, field="Opening stock", allow_negative=False)
    if StockMovement.objects.filter(variant=variant, branch=branch).exists():
        raise DomainError(
            "This product already has stock history here; use an adjustment.",
            code="opening_stock_exists",
        )
    if quantity == 0:
        return None
    movement, level = record_movement(
        variant=variant,
        branch=branch,
        qty_delta=quantity,
        reason=StockMovement.Reason.OPENING,
        actor=actor,
        unit_cost=variant.cost_price,
    )
    audit.record(
        action="stock.opening_set",
        target_type="variant",
        target_id=variant.id,
        actor=actor,
        branch=branch,
        after={"on_hand": str(level.on_hand)},
    )
    return movement


# ---------------------------------------------------------------- batches (doc 30)


def batches_on():
    """Whether the business uses batches and expiry. Ask once per request."""
    return modules.is_on("batches")


def require_batches():
    if not batches_on():
        raise PermissionDeniedError(
            "\u201cBatches and expiry\u201d is turned off for this business.", code="module_off"
        )


def tracks_batches(variant):
    """For a business with the module on: whether this product's stock is held in batches."""
    return variant.product.track_stock and variant.product.track_batches


def find_or_create_batch(variant, number, expiry_date):
    """The batch with this number, made if new. A number already on file with another date
    is refused, so that a typing mistake is caught."""
    number = (number or "").strip()
    if not number or expiry_date is None:
        raise DomainError(
            f"Give the batch number and expiry date of {variant}.", code="batch_required"
        )
    if len(number) > 60:
        raise DomainError("The batch number is too long.", code="validation_error")
    batch, created = Batch.objects.get_or_create(
        variant=variant, number=number, defaults={"expiry_date": expiry_date}
    )
    if not created and batch.expiry_date != expiry_date:
        raise ConflictError(
            f"Batch {number} of {variant} is on file as expiring on "
            f"{batch.expiry_date.isoformat()}. Check the date.",
            code="batch_expiry_mismatch",
        )
    return batch


def unbatched(variant, branch):
    """Stock held beyond what the batches add up to. Below zero when stock left without a
    batch being named (sales, until doc 30 stage 2)."""
    held = BatchLevel.objects.filter(batch__variant=variant, branch=branch).aggregate(
        total=Sum("on_hand")
    )["total"]
    return on_hand(variant, branch) - (held or Decimal("0"))


def batched(variant):
    """Whether stock work on this product has to say which batch."""
    return batches_on() and tracks_batches(variant)


def batch_level(variant, branch, batch):
    """What a branch holds of one batch; None is the stock that is in no batch."""
    if batch is None:
        return unbatched(variant, branch)
    level = BatchLevel.objects.filter(batch=batch, branch=branch).first()
    return level.on_hand if level else Decimal("0")


def _batch_of(variant, batch):
    """The batch a line names, or None where batches don't apply."""
    if batch is None or not batched(variant):
        return None
    if batch.variant_id != variant.id:
        raise DomainError("That batch is of another product.", code="invalid_batch")
    return batch


def _require_held(variant, branch, batch, quantity):
    """Refuse to take more of a batch (or of the stock in none) than is there. Call with the
    change counter held."""
    held = max(batch_level(variant, branch, batch), Decimal("0"))
    if quantity > held:
        where = f"batch {batch.number}" if batch else "no batch"
        raise DomainError(
            f"Only {held.normalize():f} of {variant} in {where} here.",
            code="not_enough_stock",
            extra={
                "variant": str(variant.id),
                "batch": str(batch.id) if batch else None,
                "on_hand": str(held),
            },
        )


def holds_batches(variant, branch):
    """Whether any of this product's stock at the branch is recorded in a batch."""
    held = BatchLevel.objects.filter(batch__variant=variant, branch=branch).exclude(on_hand=0)
    return batched(variant) and held.exists()


def business_date(moment):
    """The calendar day of `moment` where the business trades."""
    return moment.astimezone(ZoneInfo(orgs.primary_organisation().timezone)).date()


def allocate_sale(*, variant, branch, quantity, named, sold_on):
    """Which batches a sale that has happened took `quantity` from (doc 30 §4.5).

    `named` is what the till says was handed over, [(batch id, quantity)], and is believed.
    Anything it did not name goes to the batch expiring first, leaving out those expired on
    the day of the sale, and never below zero; what is left has no batch. Returns
    (parts, problems): parts is [(Batch or None, quantity)], adding up to `quantity`, and
    problems is [(code, Batch or None)]. Call with the change counter held."""
    held = {
        level.batch_id: level
        for level in BatchLevel.objects.filter(
            batch__variant=variant, branch=branch
        ).select_related("batch")
    }
    taken, batches, problems = {}, {}, []
    remaining = quantity

    def take(batch, amount):
        nonlocal remaining
        if amount > 0:
            batches[batch.id] = batch
            taken[batch.id] = taken.get(batch.id, Decimal("0")) + amount
            remaining -= amount

    known = {b.id: b for b in Batch.objects.filter(variant=variant, pk__in=[n for n, _ in named])}
    for batch_id, amount in named:
        batch = known.get(uuid.UUID(str(batch_id)))
        if batch is None:
            problems.append(("batch_unknown", None))
            continue
        take(batch, min(amount, remaining))
    for batch_id in list(taken):
        batch = batches[batch_id]
        if batch.expiry_date < sold_on:
            problems.append(("expired_batch_sold", batch))
        level = held.get(batch_id)
        if (level.on_hand if level else Decimal("0")) < taken[batch_id]:
            problems.append(("batch_short", batch))
    for level in sorted(held.values(), key=lambda lv: (lv.batch.expiry_date, lv.batch.number)):
        if level.batch.expiry_date >= sold_on:
            free = level.on_hand - taken.get(level.batch_id, Decimal("0"))
            take(level.batch, min(free, remaining))

    parts = [(batches[batch_id], amount) for batch_id, amount in taken.items()]
    if remaining > 0:
        parts.append((None, remaining))
    return parts, problems


def return_parts(*, sale_id, reversal_ids, variant, quantity):
    """Which batches `quantity` coming back from a sale goes into: those the sale took it
    from, less what earlier returns of the same sale already put back. Anything beyond that
    has no batch. Returns [(Batch or None, quantity)]."""
    moves = StockMovement.objects.filter(variant=variant, batch__isnull=False)
    pool = {}
    for batch_id, delta in moves.filter(
        source_type="sale", source_id=sale_id, reason=StockMovement.Reason.SALE
    ).values_list("batch_id", "qty_delta"):
        pool[batch_id] = pool.get(batch_id, Decimal("0")) - delta
    for batch_id, delta in moves.filter(
        source_id__in=reversal_ids, reason=StockMovement.Reason.RETURN
    ).values_list("batch_id", "qty_delta"):
        pool[batch_id] = pool.get(batch_id, Decimal("0")) - delta
    parts, remaining = [], quantity
    for batch in Batch.objects.filter(pk__in=pool).order_by("-expiry_date", "number"):
        amount = min(pool[batch.id], remaining)
        if amount > 0:
            parts.append((batch, amount))
            remaining -= amount
    if remaining > 0:
        parts.append((None, remaining))
    return parts


def batch_problems():
    """Where batch quantities are wrong or need a count, in words: a batch that disagrees
    with its own ledger (should never happen), one below zero, and stock sold or moved
    without a batch."""
    from apps.organisations.models import Branch

    ledger = {
        (row["batch_id"], row["branch_id"]): row["total"]
        for row in StockMovement.objects.filter(batch__isnull=False)
        .values("batch_id", "branch_id")
        .annotate(total=Sum("qty_delta"))
    }
    problems = []
    levels = BatchLevel.objects.select_related("batch__variant__product")
    for level in levels:
        name = f"{level.batch.variant}, batch {level.batch.number}"
        moved = ledger.get((level.batch_id, level.branch_id), Decimal("0"))
        if moved != level.on_hand:
            problems.append(f"{name}: recorded {level.on_hand}, the ledger says {moved}.")
        elif level.on_hand < 0:
            problems.append(f"{name}: below zero ({level.on_hand}). Count it.")
    if batches_on():
        for branch in Branch.objects.all():
            for variant, left in unbatched_at(branch):
                if left < 0:
                    problems.append(
                        f"{variant} at {branch.name}: {-left} sold or moved without a batch."
                    )
    return problems


def unbatched_at(branch):
    """[(variant, quantity)] for every batch-tracked product whose stock at the branch is not
    fully in batches. Two queries, however many products there are."""
    held = dict(
        BatchLevel.objects.filter(branch=branch)
        .values_list("batch__variant_id")
        .annotate(total=Sum("on_hand"))
    )
    levels = (
        StockLevel.objects.filter(
            branch=branch,
            variant__product__track_batches=True,
            variant__product__is_active=True,
            variant__is_active=True,
        )
        .select_related("variant__product")
        .order_by("variant__product__name", "variant__name")
    )
    rows = [(lv.variant, lv.on_hand - held.get(lv.variant_id, Decimal("0"))) for lv in levels]
    return [(variant, left) for variant, left in rows if left != 0]


@transaction.atomic
def assign_batches(*, actor, variant, branch, entries):
    """The opening batch count: stock already on the shelf is put into its batches. The
    total does not change. `entries` is [{"batch_number", "expiry_date", "quantity"}].
    A date already past is allowed here, because expired stock must be recordable."""
    require_batches()
    if not check(actor, "inventory.stock.adjust", branch_id=branch.id):
        _deny("You cannot adjust stock at this branch.")
    if not tracks_batches(variant):
        raise DomainError(f"{variant} does not track batches.", code="batches_not_tracked")
    if not entries:
        raise DomainError("Add at least one batch.", code="no_lines")
    hold_change_counter()  # the remainder is read under the same lock movements take
    checked = [
        (
            find_or_create_batch(variant, entry["batch_number"], entry["expiry_date"]),
            validate_quantity(
                entry["quantity"], field="Quantity", allow_negative=False, allow_zero=False
            ),
        )
        for entry in entries
    ]
    total = sum((quantity for _batch, quantity in checked), Decimal("0"))
    free = max(unbatched(variant, branch), Decimal("0"))
    if total > free:
        raise DomainError(
            f"Only {free.normalize():f} of {variant} has no batch here. "
            "Correct the stock count first.",
            code="batch_over_count",
            extra={"unbatched": str(free)},
        )
    for batch, quantity in checked:
        for delta, into in ((-quantity, None), (quantity, batch)):
            record_movement(
                variant=variant,
                branch=branch,
                qty_delta=delta,
                reason=StockMovement.Reason.BATCH_ASSIGNED,
                actor=actor,
                batch=into,
                note=f"Batch {batch.number}",
            )
    audit.record(
        action="stock.batches_counted",
        target_type="variant",
        target_id=variant.id,
        actor=actor,
        branch=branch,
        after={"batches": ", ".join(batch.number for batch, _q in checked), "quantity": str(total)},
    )


def _tracked(variant):
    if not variant.product.track_stock:
        raise DomainError(f"{variant} does not track stock.", code="stock_not_tracked")


def _currency():
    return orgs.primary_organisation().currency


# ---------------------------------------------------------------- transfers (step 4.6)


def _deny(message):
    raise PermissionDeniedError(message)


@transaction.atomic
def send_transfer(*, actor, from_branch, to_branch, lines, note=""):
    """Send stock to another branch. It leaves the sending branch now and is "in transit"
    until the other branch receives it. ``lines``: [{"variant": Variant, "quantity": n}]."""
    if from_branch.id == to_branch.id:
        raise DomainError("Choose a different branch to send to.", code="same_branch")
    if not check(actor, TRANSFER_SEND, branch_id=from_branch.id):
        _deny("You cannot send stock from this branch.")
    if not lines:
        raise DomainError("Add at least one product.", code="no_lines")
    seen = set()
    checked = []
    hold_change_counter()  # stock is read under the lock movements take
    for line in lines:
        variant = line["variant"]
        _tracked(variant)
        batch = _batch_of(variant, line.get("batch"))
        key = (variant.id, batch.id if batch else None)
        if key in seen:
            raise DomainError(f"{variant} is listed twice.", code="duplicate_line")
        seen.add(key)
        quantity = validate_quantity(
            line["quantity"], field="Quantity", allow_negative=False, allow_zero=False
        )
        available = on_hand(variant, from_branch)
        if batched(variant):
            _require_held(variant, from_branch, batch, quantity)
        elif quantity > available:
            raise DomainError(
                f"Only {available.normalize():f} of {variant} in stock here.",
                code="not_enough_stock",
                extra={"variant": str(variant.id), "on_hand": str(available)},
            )
        checked.append((variant, quantity, batch))
    transfer = create_numbered(
        StockTransfer,
        "TR",
        from_branch=from_branch,
        to_branch=to_branch,
        note=(note or "").strip()[:300],
        sent_by=actor,
        sent_at=timezone.now(),
    )
    for variant, quantity, batch in checked:
        StockTransferLine.objects.create(
            transfer=transfer,
            variant=variant,
            batch=batch,
            quantity_sent=quantity,
            unit_cost=variant.cost_price,
        )
        record_movement(
            variant=variant,
            branch=from_branch,
            qty_delta=-quantity,
            reason=StockMovement.Reason.TRANSFER_OUT,
            actor=actor,
            source_type="stock_transfer",
            source_id=transfer.id,
            unit_cost=variant.cost_price,
            note=f"To {to_branch.name} ({transfer.number})",
            batch=batch,
        )
    audit.record(
        action="stock_transfer.sent",
        target_type="stock_transfer",
        target_id=transfer.id,
        actor=actor,
        branch=from_branch,
        after={
            "number": transfer.number,
            "to_branch": str(to_branch.id),
            "lines": [
                {"variant": str(v.id), "quantity": str(q), **({"batch": b.number} if b else {})}
                for v, q, b in checked
            ],
        },
        reason=transfer.note,
    )
    return transfer


def _lock_transfer(transfer_id):
    transfer = StockTransfer.objects.select_for_update().filter(pk=transfer_id).first()
    if transfer is None:
        raise DomainError("Unknown transfer.", code="not_found", status_code=404)
    return transfer


def _in_transit(transfer):
    if transfer.status != StockTransfer.Status.SENT:
        raise DomainError(
            f"This transfer is already {transfer.status}.", code="transfer_not_in_transit"
        )


@transaction.atomic
def receive_transfer(*, actor, transfer_id, received=None, note=""):
    """The receiving branch counts what arrived. ``received``: {line id: quantity}; a line
    left out arrived in full. Less than sent is recorded as a shortfall (a note is needed);
    more than sent is refused: send the extra as a new transfer."""
    transfer = _lock_transfer(transfer_id)
    _in_transit(transfer)
    if not check(actor, TRANSFER_RECEIVE, branch_id=transfer.to_branch_id):
        _deny("You cannot receive stock at this branch.")
    received = {str(k): v for k, v in (received or {}).items()}
    lines = list(transfer.lines.select_related("variant__product", "batch"))
    unknown = set(received) - {str(line.id) for line in lines}
    if unknown:
        raise DomainError("A line is not part of this transfer.", code="invalid_line")
    short = []
    for line in lines:
        quantity = received.get(str(line.id), line.quantity_sent)
        quantity = validate_quantity(quantity, field="Quantity received", allow_negative=False)
        if quantity > line.quantity_sent:
            raise DomainError(
                f"More {line.variant} than was sent. Receive what was sent and "
                "record the extra separately.",
                code="over_receipt",
                extra={"line": str(line.id)},
            )
        line.quantity_received = quantity
        if quantity < line.quantity_sent:
            short.append(line)
    note = (note or "").strip()[:300]
    if short and not note:
        raise DomainError(
            "Some items are missing. Add a note saying what happened.", code="note_required"
        )
    for line in lines:
        line.save(update_fields=["quantity_received", "updated_at"])
        if line.quantity_received > 0:
            record_movement(
                variant=line.variant,
                branch=transfer.to_branch,
                qty_delta=line.quantity_received,
                reason=StockMovement.Reason.TRANSFER_IN,
                actor=actor,
                source_type="stock_transfer",
                source_id=transfer.id,
                unit_cost=line.unit_cost,
                note=f"From {transfer.from_branch.name} ({transfer.number})",
                batch=line.batch,
            )
    transfer.status = StockTransfer.Status.RECEIVED
    transfer.received_by = actor
    transfer.received_at = timezone.now()
    transfer.receive_note = note
    transfer.save(
        update_fields=["status", "received_by", "received_at", "receive_note", "updated_at"]
    )
    audit.record(
        action="stock_transfer.received",
        target_type="stock_transfer",
        target_id=transfer.id,
        actor=actor,
        branch=transfer.to_branch,
        before={"status": StockTransfer.Status.SENT},
        after={
            "status": transfer.status,
            "short": [
                {
                    "variant": str(line.variant_id),
                    "sent": str(line.quantity_sent),
                    "received": str(line.quantity_received),
                }
                for line in short
            ],
        },
        reason=note,
    )
    return transfer


@transaction.atomic
def cancel_transfer(*, actor, transfer_id, reason=""):
    """Call a transfer back before it is received: the stock returns to the sender."""
    transfer = _lock_transfer(transfer_id)
    _in_transit(transfer)
    if not check(actor, TRANSFER_SEND, branch_id=transfer.from_branch_id):
        _deny("You cannot cancel transfers from this branch.")
    reason = (reason or "").strip()[:300]
    if not reason:
        raise DomainError("Say why the transfer is cancelled.", code="note_required")
    for line in transfer.lines.select_related("variant", "batch"):
        record_movement(
            variant=line.variant,
            branch=transfer.from_branch,
            qty_delta=line.quantity_sent,
            reason=StockMovement.Reason.TRANSFER_IN,
            actor=actor,
            source_type="stock_transfer",
            source_id=transfer.id,
            unit_cost=line.unit_cost,
            note=f"Cancelled {transfer.number}",
            batch=line.batch,
        )
    transfer.status = StockTransfer.Status.CANCELLED
    transfer.receive_note = reason
    transfer.save(update_fields=["status", "receive_note", "updated_at"])
    audit.record(
        action="stock_transfer.cancelled",
        target_type="stock_transfer",
        target_id=transfer.id,
        actor=actor,
        branch=transfer.from_branch,
        before={"status": StockTransfer.Status.SENT},
        after={"status": transfer.status},
        reason=reason,
    )
    return transfer


# ---------------------------------------------------------------- stocktakes (step 4.6)


def _lock_stocktake(stocktake_id):
    stocktake = Stocktake.objects.select_for_update().filter(pk=stocktake_id).first()
    if stocktake is None:
        raise DomainError("Unknown stocktake.", code="not_found", status_code=404)
    return stocktake


def _status(stocktake, *allowed):
    if stocktake.status not in allowed:
        raise DomainError(
            f"This stocktake is {stocktake.get_status_display().lower()}.",
            code="stocktake_wrong_status",
        )


def _may_count(actor, stocktake):
    if not check(actor, STOCK_ADJUST, branch_id=stocktake.branch_id):
        _deny("You cannot count stock at this branch.")


@transaction.atomic
def start_stocktake(*, actor, branch, note="", variants=None):
    """A count sheet for every stock-tracked product (or the ones given). Each line records
    what the system expected at the moment it is counted, so sales during the count are
    not counted as differences."""
    if not check(actor, STOCK_ADJUST, branch_id=branch.id):
        _deny("You cannot count stock at this branch.")
    open_ = Stocktake.objects.filter(
        branch=branch,
        status__in=[Stocktake.Status.COUNTING, Stocktake.Status.WAITING_APPROVAL],
    ).first()
    if open_:
        raise DomainError(
            f"Stocktake {open_.number} is still open at this branch. Finish or cancel it first.",
            code="stocktake_open",
            extra={"stocktake": str(open_.id)},
        )
    if variants is None:
        variants = list(
            Variant.objects.filter(
                is_active=True, product__is_active=True, product__track_stock=True
            ).select_related("product")
        )
    else:
        for variant in variants:
            _tracked(variant)
    if not variants:
        raise DomainError("There are no stock-tracked products to count.", code="no_lines")
    stocktake = create_numbered(
        Stocktake, "ST", branch=branch, note=(note or "").strip()[:300], started_by=actor
    )
    # A batched product gets a row for each batch the branch holds, then one for the stock
    # in none.
    rows = {v.id: [None] for v in variants}
    if batches_on():
        by_batch = {v.id for v in variants if v.product.track_batches}
        held = (
            BatchLevel.objects.filter(branch=branch, batch__variant_id__in=by_batch)
            .exclude(on_hand=0)
            .select_related("batch")
        )
        for level in held:
            rows[level.batch.variant_id].insert(0, level.batch)
    StocktakeLine.objects.bulk_create(
        [
            StocktakeLine(
                stocktake=stocktake,
                variant=variant,
                batch=batch,
                unit_cost=variant.cost_price,
                tenant_id=stocktake.tenant_id,
            )
            for variant in {v.id: v for v in variants}.values()
            for batch in rows[variant.id]
        ]
    )
    audit.record(
        action="stocktake.started",
        target_type="stocktake",
        target_id=stocktake.id,
        actor=actor,
        branch=branch,
        after={"number": stocktake.number, "lines": len(variants)},
        reason=stocktake.note,
    )
    return stocktake


@transaction.atomic
def count_line(
    *,
    actor,
    stocktake_id,
    variant_id,
    counted,
    batch_id=None,
    batch_number=None,
    expiry_date=None,
):
    """Record (or clear, with None) the count for one row of the sheet. A recount replaces the
    count and the expected quantity: the sheet is a draft until it is applied. A batch found
    on the shelf that has no row is named by its number and date, and gets one."""
    stocktake = _lock_stocktake(stocktake_id)
    _status(stocktake, Stocktake.Status.COUNTING)
    _may_count(actor, stocktake)
    sheet = stocktake.lines.select_related("variant__product", "batch").filter(
        variant_id=variant_id
    )
    if batch_number:
        first = sheet.first()
        if first is None or not batched(first.variant) or expiry_date is None:
            raise DomainError("This batch cannot be added to the sheet.", code="invalid_line")
        batch = find_or_create_batch(first.variant, batch_number, expiry_date)
        line = sheet.filter(batch=batch).first() or StocktakeLine.objects.create(
            stocktake=stocktake, variant=first.variant, batch=batch, unit_cost=first.unit_cost
        )
    else:
        line = sheet.filter(batch_id=batch_id).first()
    if line is None:
        raise DomainError("This product is not on the count sheet.", code="invalid_line")
    if counted is None:
        line.counted = line.expected = line.counted_at = line.counted_by = None
    else:
        line.counted = validate_quantity(counted, field="Counted", allow_negative=False)
        hold_change_counter()
        by_batch = line.batch is not None or batched(line.variant)
        line.expected = (
            batch_level(line.variant, stocktake.branch, line.batch)
            if by_batch
            else on_hand(line.variant, stocktake.branch)
        )
        line.counted_at = timezone.now()
        line.counted_by = actor
    line.save()
    return line


def stocktake_totals(stocktake):
    """Counted products, those that differ, their value at cost (sum of |difference| x cost),
    and the share of counted products that differ, in percent. A batched product is one
    product: stock moving between its rows is not a difference."""
    net = {}
    for line in stocktake.lines.all():
        if line.counted is None:
            continue
        total, cost = net.get(line.variant_id, (Decimal("0"), line.unit_cost or 0))
        net[line.variant_id] = (total + line.difference, cost)
    counted = len(net)
    different = sum(1 for total, _cost in net.values() if total)
    value = sum((abs(total) * cost for total, cost in net.values()), Decimal("0"))
    places = Decimal(1).scaleb(-minor_units(_currency()))
    percent = (Decimal(different) * 100 / counted).quantize(Decimal("0.01")) if counted else None
    return {
        "lines_counted": counted,
        "lines_different": different,
        "difference_value": value.quantize(places, rounding=ROUND_HALF_UP),
        "percent_different": percent,
    }


@transaction.atomic
def submit_stocktake(*, actor, stocktake_id, device=None):
    """Finish counting. Small differences are applied at once; larger ones (D12) wait for
    a manager's approval. Products not counted are left as they are."""
    stocktake = _lock_stocktake(stocktake_id)
    _status(stocktake, Stocktake.Status.COUNTING)
    _may_count(actor, stocktake)
    totals = stocktake_totals(stocktake)
    if not totals["lines_counted"]:
        raise DomainError("Count at least one product first.", code="nothing_counted")
    stocktake.lines_counted = totals["lines_counted"]
    stocktake.lines_different = totals["lines_different"]
    stocktake.difference_value = totals["difference_value"]
    stocktake.submitted_by = actor
    stocktake.submitted_at = timezone.now()
    request = None
    if totals["lines_different"]:
        request, _policy = approvals.create_request(
            actor=actor,
            device=device,
            action=approvals.STOCKTAKE,
            summary=(
                f"Stocktake {stocktake.number}: {totals['lines_different']} of "
                f"{totals['lines_counted']} counted items differ"
            ),
            amount=totals["difference_value"],
            percent=totals["percent_different"],
            branch_id=stocktake.branch_id,
            target_type="stocktake",
            target_id=stocktake.id,
            after={
                "lines_counted": totals["lines_counted"],
                "lines_different": totals["lines_different"],
                "percent_different": str(totals["percent_different"]),
            },
            reason=stocktake.note,
        )
    audit.record(
        action="stocktake.submitted",
        target_type="stocktake",
        target_id=stocktake.id,
        actor=actor,
        device=device,
        branch=stocktake.branch_id,
        after={
            **{k: str(v) for k, v in totals.items()},
            "needs_approval": request is not None,
        },
        approval_request_id=request.id if request else None,
    )
    if request is None:
        return _apply(stocktake, actor=actor)
    stocktake.status = Stocktake.Status.WAITING_APPROVAL
    stocktake.approval_request_id = request.id
    stocktake.save()
    return stocktake


def _apply(stocktake, *, actor, approval_request_id=None):
    """Post each counted difference to the ledger as a stocktake movement. The difference
    is counted minus expected at the moment of counting, added to today's stock."""
    lines = stocktake.lines.select_related("variant", "batch").filter(counted__isnull=False)
    for line in lines:
        if not line.difference:
            continue
        record_movement(
            variant=line.variant,
            branch=stocktake.branch,
            qty_delta=line.difference,
            reason=StockMovement.Reason.STOCKTAKE,
            actor=actor,
            source_type="stocktake",
            source_id=stocktake.id,
            unit_cost=line.unit_cost,
            note=f"Stocktake {stocktake.number}",
            batch=line.batch,
        )
    stocktake.status = Stocktake.Status.APPLIED
    stocktake.applied_at = timezone.now()
    stocktake.save()
    audit.record(
        action="stocktake.applied",
        target_type="stocktake",
        target_id=stocktake.id,
        actor=actor,
        branch=stocktake.branch_id,
        after={
            "lines_counted": stocktake.lines_counted,
            "lines_different": stocktake.lines_different,
            "difference_value": str(stocktake.difference_value),
        },
        approval_request_id=approval_request_id or stocktake.approval_request_id,
    )
    return stocktake


@transaction.atomic
def approve_stocktake(*, approver, stocktake_id, device=None, reason=""):
    """A manager approves the differences and they are applied at once."""
    stocktake = _lock_stocktake(stocktake_id)
    _status(stocktake, Stocktake.Status.WAITING_APPROVAL)
    request_id = stocktake.approval_request_id
    if approvals.request_status(request_id) == "pending":
        approvals.decide_remote(
            request_id, approver=approver, decision="approved", device=device, reason=reason
        )
    approvals.use(
        request_id,
        action=approvals.STOCKTAKE,
        actor=approver,
        target_type="stocktake",
        target_id=stocktake.id,
    )
    return _apply(stocktake, actor=approver, approval_request_id=request_id)


@transaction.atomic
def decline_stocktake(*, approver, stocktake_id, device=None, reason=""):
    """A manager sends the count back: the sheet is open for recounting."""
    stocktake = _lock_stocktake(stocktake_id)
    _status(stocktake, Stocktake.Status.WAITING_APPROVAL)
    approvals.decide_remote(
        stocktake.approval_request_id,
        approver=approver,
        decision="declined",
        device=device,
        reason=reason,
    )
    return _back_to_counting(stocktake, actor=approver, reason=reason)


@transaction.atomic
def reopen_stocktake(*, actor, stocktake_id):
    """Back to counting while waiting (to fix a count) or after a decline or expiry."""
    stocktake = _lock_stocktake(stocktake_id)
    _status(stocktake, Stocktake.Status.WAITING_APPROVAL)
    _may_count(actor, stocktake)
    status = approvals.request_status(stocktake.approval_request_id)
    if status == "approved":
        raise DomainError(
            "This stocktake is approved. Apply it, or cancel it.", code="stocktake_approved"
        )
    if status == "pending":
        approvals.withdraw(stocktake.approval_request_id, actor=actor)
    return _back_to_counting(stocktake, actor=actor)


def _back_to_counting(stocktake, *, actor, reason=""):
    stocktake.status = Stocktake.Status.COUNTING
    stocktake.approval_request_id = None
    stocktake.submitted_at = stocktake.submitted_by = None
    stocktake.save()
    audit.record(
        action="stocktake.reopened",
        target_type="stocktake",
        target_id=stocktake.id,
        actor=actor,
        branch=stocktake.branch_id,
        after={"status": stocktake.status},
        reason=reason,
    )
    return stocktake


@transaction.atomic
def cancel_stocktake(*, actor, stocktake_id, reason=""):
    """Throw the count away. Nothing is posted to the ledger."""
    stocktake = _lock_stocktake(stocktake_id)
    _status(stocktake, Stocktake.Status.COUNTING, Stocktake.Status.WAITING_APPROVAL)
    _may_count(actor, stocktake)
    if stocktake.approval_request_id and (
        approvals.request_status(stocktake.approval_request_id) == "pending"
    ):
        approvals.withdraw(stocktake.approval_request_id, actor=actor)
    stocktake.status = Stocktake.Status.CANCELLED
    stocktake.save()
    audit.record(
        action="stocktake.cancelled",
        target_type="stocktake",
        target_id=stocktake.id,
        actor=actor,
        branch=stocktake.branch_id,
        after={"status": stocktake.status},
        reason=(reason or "").strip()[:200],
    )
    return stocktake


@transaction.atomic
def apply_stocktake(*, actor, stocktake_id):
    """Apply a stocktake a manager approved from the approvals screen."""
    stocktake = _lock_stocktake(stocktake_id)
    _status(stocktake, Stocktake.Status.WAITING_APPROVAL)
    _may_count(actor, stocktake)
    request_id = stocktake.approval_request_id
    approvals.use(
        request_id,
        action=approvals.STOCKTAKE,
        actor=actor,
        target_type="stocktake",
        target_id=stocktake.id,
    )
    return _apply(stocktake, actor=actor, approval_request_id=request_id)


def expiry_notice(membership, device):
    """The /me section for people who look after stock: how many batches held are expired or
    expiring soon, in the branches they may see. None when there is nothing to say."""
    org = orgs.primary_organisation()
    if not modules.is_on("batches", org) or not check(membership, "inventory.stock.adjust"):
        return None
    today = business_date(timezone.now())
    held = BatchLevel.objects.filter(on_hand__gt=0)
    branches = scope_branch_ids(membership, "inventory.stock.adjust")
    if branches is not None:
        held = held.filter(branch_id__in=branches)
    expired = held.filter(batch__expiry_date__lt=today).count()
    soon = held.filter(
        batch__expiry_date__gte=today,
        batch__expiry_date__lte=today + timedelta(days=org.expiring_soon_days),
    ).count()
    if not expired and not soon:
        return None
    return {"expired": expired, "soon": soon, "days": org.expiring_soon_days}
