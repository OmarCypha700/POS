"""Suppliers, purchase orders, goods received and supplier payments (step 4.7). Online only
(D9): these are ordinary API calls, not sync events. See models.py for the idea."""

from decimal import ROUND_HALF_UP, Decimal

from django.db import transaction
from django.utils import timezone

from apps.audit import services as audit
from apps.catalogue import services as catalogue
from apps.inventory import services as inventory
from apps.inventory.models import StockMovement
from apps.organisations import services as orgs
from apps.platform_core.errors import DomainError, PermissionDeniedError
from apps.platform_core.models import next_change_seq
from apps.platform_core.money import format_money, minor_units, validate_money, validate_quantity
from apps.platform_core.numbering import create_numbered
from apps.platform_core.policy import check

from .models import (
    GoodsReceipt,
    GoodsReceiptLine,
    PurchaseOrder,
    PurchaseOrderLine,
    Supplier,
    SupplierLedgerEntry,
)

ORDER_MANAGE = "purchasing.order.manage"
GOODS_RECEIVE = "purchasing.goods.receive"
SUPPLIER_FIELDS = ["name", "phone", "email", "address", "note", "is_active"]
OPEN_ORDER = (PurchaseOrder.Status.ORDERED, PurchaseOrder.Status.PARTLY_RECEIVED)


def _currency():
    return orgs.primary_organisation().currency


def _money(value, field="Amount", allow_negative=False):
    return validate_money(value, _currency(), field=field, allow_negative=allow_negative)


def _round(amount):
    return amount.quantize(Decimal(1).scaleb(-minor_units(_currency())), rounding=ROUND_HALF_UP)


def _text(value, limit):
    return (value or "").strip()[:limit]


def _deny(message):
    raise PermissionDeniedError(message)


def _not_found(what):
    return DomainError(f"Unknown {what}.", code="not_found", status_code=404)


# ---------------------------------------------------------------- suppliers


def _clean_name(name):
    name = _text(name, 120)
    if not name:
        raise DomainError("Give the supplier a name.", code="validation_error")
    return name


def _ensure_unique_name(name, exclude_id=None):
    clash = Supplier.objects.filter(name__iexact=name).exclude(pk=exclude_id).first()
    if clash:
        raise DomainError(
            f"There is already a supplier called {clash.name}.",
            code="duplicate_supplier",
            extra={"supplier": str(clash.id)},
        )


def get_supplier(supplier_id, *, lock=False):
    qs = Supplier.objects.select_for_update() if lock else Supplier.objects
    supplier = qs.filter(pk=supplier_id).first()
    if supplier is None:
        raise _not_found("supplier")
    return supplier


@transaction.atomic
def create_supplier(
    *,
    actor,
    name,
    phone="",
    email="",
    address="",
    note="",
    opening_balance=None,
    opening_balance_on=None,
):
    """A supplier. ``opening_balance``: what the business already owes them (negative: they
    owe the business), entered once when the supplier is added."""
    name = _clean_name(name)
    _ensure_unique_name(name)
    supplier = Supplier.objects.create(
        name=name,
        phone=_text(phone, 30),
        email=_text(email, 254),
        address=_text(address, 200),
        note=_text(note, 300),
    )
    audit.record(
        action="supplier.created",
        target_type="supplier",
        target_id=supplier.id,
        actor=actor,
        after=audit.snapshot(supplier, SUPPLIER_FIELDS),
    )
    if opening_balance is not None:
        amount = _money(opening_balance, "Opening balance", allow_negative=True)
        if amount:
            supplier = get_supplier(supplier.id, lock=True)
            _post(
                supplier,
                kind=SupplierLedgerEntry.Kind.OPENING_BALANCE,
                amount=amount,
                actor=actor,
                occurred_on=opening_balance_on or timezone.localdate(),
                note="Owed when the supplier was added",
            )
    return supplier


@transaction.atomic
def update_supplier(supplier_id, *, actor, **changes):
    supplier = get_supplier(supplier_id, lock=True)
    unknown = set(changes) - set(SUPPLIER_FIELDS)
    if unknown:
        raise DomainError(f"Unknown fields: {sorted(unknown)}", code="validation_error")
    before = audit.snapshot(supplier, SUPPLIER_FIELDS)
    if "name" in changes:
        changes["name"] = _clean_name(changes["name"])
        _ensure_unique_name(changes["name"], exclude_id=supplier.id)
    limits = {"phone": 30, "email": 254, "address": 200, "note": 300}
    for field, value in changes.items():
        setattr(supplier, field, _text(value, limits[field]) if field in limits else value)
    supplier.save()
    after = audit.snapshot(supplier, SUPPLIER_FIELDS)
    if after != before:
        audit.record(
            action="supplier.updated",
            target_type="supplier",
            target_id=supplier.id,
            actor=actor,
            before=before,
            after=after,
        )
    return supplier


def _post(supplier, *, kind, amount, actor, occurred_on, **fields):
    """Append a ledger entry and move the balance with it. ``supplier`` must be locked."""
    supplier.balance = supplier.balance + amount
    entry = SupplierLedgerEntry.objects.create(
        supplier=supplier,
        seq=next_change_seq(),
        kind=kind,
        amount=amount,
        balance_after=supplier.balance,
        currency=_currency(),
        membership=actor,
        occurred_on=occurred_on,
        recorded_at=timezone.now(),
        **fields,
    )
    supplier.save(update_fields=["balance", "updated_at"])
    return entry


@transaction.atomic
def record_payment(*, actor, supplier_id, amount, method, reference="", note="", paid_on=None):
    """A payment made to the supplier outside the app (cash, MoMo, bank…): recorded, not
    sent. Paying more than is owed is refused, so a typing mistake cannot hide a debt."""
    supplier = get_supplier(supplier_id, lock=True)
    if method not in SupplierLedgerEntry.Method.values:
        raise DomainError("Choose how the supplier was paid.", code="invalid_method")
    amount = _money(amount, "Amount")
    if amount <= 0:
        raise DomainError("The payment must be more than zero.", code="invalid_amount")
    if amount > supplier.balance:
        owed = format_money(max(supplier.balance, Decimal(0)), _currency())
        raise DomainError(
            f"That is more than the {owed} owed to {supplier.name}.",
            code="overpayment",
            extra={"balance": format_money(supplier.balance, _currency())},
        )
    entry = _post(
        supplier,
        kind=SupplierLedgerEntry.Kind.PAYMENT,
        amount=-amount,
        actor=actor,
        occurred_on=paid_on or timezone.localdate(),
        method=method,
        reference=_text(reference, 100),
        note=_text(note, 300),
    )
    audit.record(
        action="supplier.payment_recorded",
        target_type="supplier",
        target_id=supplier.id,
        actor=actor,
        after={
            "amount": format_money(amount, _currency()),
            "method": method,
            "reference": entry.reference,
            "balance": format_money(supplier.balance, _currency()),
        },
        reason=entry.note,
    )
    return entry


# ---------------------------------------------------------------- purchase orders


def _clean_lines(lines, *, need_cost, by_batch=False):
    """[{"variant": Variant, "quantity": n, "unit_cost": x or None}] → checked tuples."""
    if not lines:
        raise DomainError("Add at least one product.", code="no_lines")
    seen = set()
    checked = []
    for line in lines:
        variant = line["variant"]
        key = variant.id
        if by_batch and inventory.tracks_batches(variant):  # one line per batch
            key = (variant.id, (line.get("batch_number") or "").strip())
        if key in seen:
            raise DomainError(f"{variant} is listed twice.", code="duplicate_line")
        seen.add(key)
        if not variant.product.track_stock:
            raise DomainError(f"{variant} does not track stock.", code="stock_not_tracked")
        quantity = validate_quantity(
            line["quantity"], field="Quantity", allow_negative=False, allow_zero=False
        )
        cost = line.get("unit_cost")
        if cost is None and need_cost:
            raise DomainError(f"Give the unit cost of {variant}.", code="cost_required")
        checked.append((variant, quantity, None if cost is None else _money(cost, "Unit cost")))
    return checked


def _lock_order(order_id):
    order = PurchaseOrder.objects.select_for_update().filter(pk=order_id).first()
    if order is None:
        raise _not_found("purchase order")
    return order


def _may_order(actor, branch_id):
    if not check(actor, ORDER_MANAGE, branch_id=branch_id):
        _deny("You cannot manage purchase orders for this branch.")


def _order_snapshot(order):
    return {
        "status": order.status,
        "supplier": str(order.supplier_id),
        "branch": str(order.branch_id),
        "lines": [
            {
                "variant": str(line.variant_id),
                "quantity": str(line.quantity_ordered),
                "unit_cost": format_money(line.unit_cost, _currency()),
            }
            for line in order.lines.order_by("created_at")
        ],
    }


def _active_supplier(supplier):
    if not supplier.is_active:
        raise DomainError(f"{supplier.name} is archived.", code="supplier_archived")


@transaction.atomic
def create_order(*, actor, supplier, branch, lines, note="", expected_on=None):
    _may_order(actor, branch.id)
    _active_supplier(supplier)
    checked = _clean_lines(lines, need_cost=False)
    order = create_numbered(
        PurchaseOrder,
        "PO",
        supplier=supplier,
        branch=branch,
        note=_text(note, 300),
        expected_on=expected_on,
        created_by=actor,
    )
    _write_lines(order, checked)
    audit.record(
        action="purchase_order.created",
        target_type="purchase_order",
        target_id=order.id,
        actor=actor,
        branch=branch,
        after=_order_snapshot(order),
    )
    return order


def _write_lines(order, checked):
    PurchaseOrderLine.objects.bulk_create(
        [
            PurchaseOrderLine(
                order=order,
                variant=variant,
                quantity_ordered=quantity,
                unit_cost=cost,
                tenant_id=order.tenant_id,
            )
            for variant, quantity, cost in checked
        ]
    )


@transaction.atomic
def update_order(order_id, *, actor, lines=None, note=None, expected_on=..., supplier=None):
    """Change a draft. Once ordered, a purchase order is what was asked of the supplier."""
    order = _lock_order(order_id)
    _may_order(actor, order.branch_id)
    if order.status != PurchaseOrder.Status.DRAFT:
        raise DomainError("Only a draft can be changed.", code="order_wrong_status")
    before = _order_snapshot(order)
    if supplier is not None:
        _active_supplier(supplier)
        order.supplier = supplier
    if note is not None:
        order.note = _text(note, 300)
    if expected_on is not ...:
        order.expected_on = expected_on
    order.save()
    if lines is not None:
        checked = _clean_lines(lines, need_cost=False)
        order.lines.all().delete()  # a draft's lines: nothing has been received against them
        _write_lines(order, checked)
    audit.record(
        action="purchase_order.updated",
        target_type="purchase_order",
        target_id=order.id,
        actor=actor,
        branch=order.branch_id,
        before=before,
        after=_order_snapshot(order),
    )
    return order


def _set_status(order, status, *, actor, action, reason=""):
    before = order.status
    order.status = status
    now = timezone.now()
    if status == PurchaseOrder.Status.ORDERED:
        order.ordered_at = now
    elif status in (PurchaseOrder.Status.CLOSED, PurchaseOrder.Status.CANCELLED):
        order.closed_at = now
    order.save()
    audit.record(
        action=action,
        target_type="purchase_order",
        target_id=order.id,
        actor=actor,
        branch=order.branch_id,
        before={"status": before},
        after={"status": status},
        reason=reason,
    )
    return order


@transaction.atomic
def place_order(order_id, *, actor):
    """The draft was sent to the supplier (by phone, WhatsApp…): goods can now arrive."""
    order = _lock_order(order_id)
    _may_order(actor, order.branch_id)
    if order.status != PurchaseOrder.Status.DRAFT:
        raise DomainError("This order was already sent.", code="order_wrong_status")
    return _set_status(
        order, PurchaseOrder.Status.ORDERED, actor=actor, action="purchase_order.ordered"
    )


@transaction.atomic
def cancel_order(order_id, *, actor, reason=""):
    """Nothing arrived and nothing will."""
    order = _lock_order(order_id)
    _may_order(actor, order.branch_id)
    if order.status not in (PurchaseOrder.Status.DRAFT, PurchaseOrder.Status.ORDERED):
        raise DomainError(
            "Goods have arrived against this order: close it instead.",
            code="order_wrong_status",
        )
    return _set_status(
        order,
        PurchaseOrder.Status.CANCELLED,
        actor=actor,
        action="purchase_order.cancelled",
        reason=_text(reason, 200),
    )


@transaction.atomic
def close_order(order_id, *, actor, reason=""):
    """Part arrived; the rest is no longer expected."""
    order = _lock_order(order_id)
    _may_order(actor, order.branch_id)
    if order.status != PurchaseOrder.Status.PARTLY_RECEIVED:
        raise DomainError("Only a partly received order can be closed.", code="order_wrong_status")
    reason = _text(reason, 200)
    if not reason:
        raise DomainError("Say why the rest is no longer expected.", code="note_required")
    return _set_status(
        order,
        PurchaseOrder.Status.CLOSED,
        actor=actor,
        action="purchase_order.closed",
        reason=reason,
    )


# ---------------------------------------------------------------- goods received


@transaction.atomic
def receive_goods(
    *,
    actor,
    lines,
    supplier=None,
    branch=None,
    purchase_order=None,
    supplier_invoice_no="",
    note="",
    invoice_date=None,
):
    """Goods arrived. Each line adds stock at the branch (a `receipt` movement at its unit
    cost) and the receipt adds what is owed to the supplier's ledger, together and linked
    both ways. Against a purchase order, the supplier and branch are the order's, a line's
    cost defaults to the agreed cost, and more than is still expected is refused."""
    order = None
    if purchase_order is not None:
        order = _lock_order(purchase_order.id)
        if order.status not in OPEN_ORDER:
            raise DomainError(
                "Goods can only be received against an order that was sent and is not finished.",
                code="order_wrong_status",
            )
        if supplier is not None and supplier.id != order.supplier_id:
            raise DomainError("This order is for another supplier.", code="order_mismatch")
        if branch is not None and branch.id != order.branch_id:
            raise DomainError("This order is for another branch.", code="order_mismatch")
        supplier, branch = order.supplier, order.branch
    if supplier is None or branch is None:
        raise DomainError("Say which supplier and branch.", code="validation_error")
    if not check(actor, GOODS_RECEIVE, branch_id=branch.id):
        _deny("You cannot receive goods at this branch.")
    supplier = get_supplier(supplier.id, lock=True)
    _active_supplier(supplier)

    order_lines = {}
    if order is not None:
        order_lines = {line.variant_id: line for line in order.lines.select_for_update().all()}
        lines = [
            {
                **line,
                "unit_cost": (
                    line.get("unit_cost")
                    if line.get("unit_cost") is not None
                    else getattr(order_lines.get(line["variant"].id), "unit_cost", None)
                ),
            }
            for line in lines
        ]
    use_batches = inventory.batches_on()
    checked = _clean_lines(lines, need_cost=True, by_batch=use_batches)
    arriving = {}  # a product on several batch lines is compared with the order as a whole
    for variant, quantity, _cost in checked:
        arriving[variant] = arriving.get(variant, Decimal(0)) + quantity
    for variant, quantity in arriving.items():
        if order is None:
            continue
        order_line = order_lines.get(variant.id)
        if order_line is None:
            raise DomainError(
                f"{variant} is not on {order.number}. Receive it without the order.",
                code="not_on_order",
            )
        still = order_line.quantity_ordered - order_line.quantity_received
        if quantity > still:
            raise DomainError(
                f"Only {still.normalize():f} more {variant} expected on "
                f"{order.number}. Receive the extra without the order.",
                code="over_receipt",
                extra={"variant": str(variant.id), "expected": str(still)},
            )

    batches = []
    for line, (variant, _quantity, _cost) in zip(lines, checked, strict=True):
        batch = None
        if use_batches and inventory.tracks_batches(variant):
            expiry = line.get("expiry_date")
            if expiry is not None and expiry < timezone.localdate():
                raise DomainError(
                    f"{variant} has already expired on {expiry.isoformat()}.", code="batch_expired"
                )
            batch = inventory.find_or_create_batch(variant, line.get("batch_number"), expiry)
        batches.append(batch)

    total = _round(sum((q * c for _v, q, c in checked), Decimal(0)))
    currency = _currency()
    receipt = create_numbered(
        GoodsReceipt,
        "GR",
        supplier=supplier,
        branch=branch,
        purchase_order=order,
        supplier_invoice_no=_text(supplier_invoice_no, 60),
        note=_text(note, 300),
        total=total,
        currency=currency,
        received_by=actor,
        received_at=timezone.now(),
    )
    for (variant, quantity, cost), batch in zip(checked, batches, strict=True):
        movement, _level = inventory.record_movement(
            batch=batch,
            variant=variant,
            branch=branch,
            qty_delta=quantity,
            reason=StockMovement.Reason.RECEIPT,
            actor=actor,
            source_type="goods_receipt",
            source_id=receipt.id,
            unit_cost=cost,
            note=f"From {supplier.name} ({receipt.number})",
        )
        order_line = order_lines.get(variant.id)
        GoodsReceiptLine.objects.create(
            receipt=receipt,
            variant=variant,
            order_line=order_line,
            quantity=quantity,
            unit_cost=cost,
            stock_movement=movement,
        )
        catalogue.record_received_cost(
            variant,
            unit_cost=cost,
            actor=actor,
            source_type="goods_receipt",
            source_id=receipt.id,
        )
        if order_line is not None:
            order_line.quantity_received += quantity
            order_line.save(update_fields=["quantity_received", "updated_at"])

    if total:
        receipt.ledger_entry = _post(
            supplier,
            kind=SupplierLedgerEntry.Kind.GOODS_RECEIVED,
            amount=total,
            actor=actor,
            occurred_on=invoice_date or timezone.localdate(),
            reference=receipt.supplier_invoice_no or receipt.number,
            note=f"Goods received {receipt.number}",
        )
        receipt.save(update_fields=["ledger_entry", "updated_at"])

    if order is not None:
        complete = all(
            line.quantity_received >= line.quantity_ordered for line in order_lines.values()
        )
        status = PurchaseOrder.Status.RECEIVED if complete else PurchaseOrder.Status.PARTLY_RECEIVED
        if status != order.status:
            _set_status(order, status, actor=actor, action=f"purchase_order.{status}")

    audit.record(
        action="goods.received",
        target_type="goods_receipt",
        target_id=receipt.id,
        actor=actor,
        branch=branch,
        after={
            "number": receipt.number,
            "supplier": str(supplier.id),
            "purchase_order": str(order.id) if order else None,
            "invoice": receipt.supplier_invoice_no,
            "total": format_money(total, currency),
            "lines": [
                {
                    "variant": str(v.id),
                    "quantity": str(q),
                    "unit_cost": format_money(c, currency),
                }
                for v, q, c in checked
            ],
        },
        reason=receipt.note,
    )
    return receipt
