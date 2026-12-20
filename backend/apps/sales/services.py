"""Recording completed sales sent by devices (doc 06 §7, doc 11 §4.2).

Policy: a structurally valid completed sale is ALWAYS recorded. Business-rule problems
(negative stock, stale price, revoked permission...) are returned as issues, which the sync
module turns into conflict records for a manager. Only structural problems (unknown register
or product, malformed amounts) reject the sale, and the device keeps it for review.
"""

from collections import OrderedDict
from datetime import timedelta
from decimal import Decimal

from django.db import transaction
from django.db.models import Sum

from apps.accounts.models import DeviceToken, Membership
from apps.approvals import services as approvals
from apps.audit import services as audit
from apps.catalogue import selectors as catalogue
from apps.catalogue.models import PriceVersion
from apps.customers import services as customers
from apps.inventory import services as inventory
from apps.inventory.models import StockMovement
from apps.organisations import selectors as org_selectors
from apps.organisations import services as orgs
from apps.payments import services as payments
from apps.platform_core.errors import DomainError
from apps.platform_core.models import hold_change_counter, taken_anywhere
from apps.platform_core.money import format_money, validate_money, validate_quantity
from apps.platform_core.policy import check

from . import calc
from .models import Sale, SaleLine, SaleRefund, SaleReversal, SaleReversalLine, SaleTender

CLOCK_SKEW_ALLOWANCE = timedelta(minutes=5)


def _issue(kind, severity, **details):
    return {"type": kind, "severity": severity, "details": details}


def _check_provider_payment(attempt_id, tender, amount, sale, membership):
    """(attempt or None, issue or None). Counts only a payment of this business that the
    provider confirmed, for this amount, by the same way of paying, used by no other sale.
    Otherwise the sale and the tender are kept (as recorded) and a manager is told."""
    attempt, problem = payments.use_for_sale(
        attempt_id,
        sale_id=sale.id,
        receipt_no=sale.receipt_no,
        amount=amount,
        currency=sale.currency,
        channel=tender["method"],
        actor=membership,
    )
    if not problem:
        return attempt, None
    return None, _issue(
        "payment_unverified",
        "high",
        payment_attempt_id=str(attempt_id),
        reference=attempt.reference if attempt else None,
        amount=format_money(amount, sale.currency),
        reason=problem,
    )


def price_current_at(variant, moment):
    """The price version in force for `variant` at `moment` (latest effective_from <= moment)."""
    return (
        PriceVersion.objects.filter(variant=variant, effective_from__lte=moment)
        .order_by("-effective_from")
        .first()
    )


def acceptable_prices(variant, moment):
    """Price versions a till could legitimately have used at `moment`.

    Device clocks drift, so a sale stamped a little before a price change (or before the
    product existed) must not be flagged. Accept the version in force at the start of the
    allowance window and any version that took effect within ±CLOCK_SKEW_ALLOWANCE.
    """
    start, end = moment - CLOCK_SKEW_ALLOWANCE, moment + CLOCK_SKEW_ALLOWANCE
    versions = list(
        PriceVersion.objects.filter(
            variant=variant, effective_from__gt=start, effective_from__lte=end
        )
    )
    in_force = price_current_at(variant, start)
    if in_force is not None:
        versions.append(in_force)
    return versions


def _given(discount, amount):
    """How a discount was given, with what it came to: {"type", "value", "amount"} or {}."""
    if not discount:
        return {}
    return {"type": discount["type"], "value": str(discount["value"]), "amount": str(amount)}


def discount_issues(
    *, sale, priced, seller, register, made_at, currency, device=None, received_at=None
):
    """Step 4.3 (D5): is the discount within the seller's limit, or covered by an approval?
    Returns (approval ids used, issues). Never refuses the sale: a discount above the limit
    without a valid approval is recorded and flagged for a manager (doc 16 §4.3)."""
    if priced.discount_total <= 0 or not approvals.policy_for(approvals.DISCOUNT).is_active:
        return [], []
    percent = priced.max_discount_percent
    limit = approvals.discount_limit(seller, branch_id=register.branch_id, register_id=register.id)
    if limit is not None and percent <= limit:
        return [], []
    reason = "no_approval"
    for ref in sale.get("approvals") or []:
        if ref.get("action") != approvals.DISCOUNT:
            continue
        if ref.get("offline"):  # signed by a manager on a till without internet (step 4.5)
            used, reason = approvals.use_offline(
                ref,
                action=approvals.DISCOUNT,
                actor=seller,
                requested_by=sale.get("seller_membership_id") or seller.pk,
                amount=priced.discount_total,
                currency=currency,
                percent=percent,
                target_type="sale",
                target_id=sale["id"],
                record_id=sale["id"],
                made_at=made_at,
                received_at=received_at or made_at,
                device=device,
                branch_id=register.branch_id,
                register_id=register.id,
                summary=f"Discount of {format_money(priced.discount_total, currency)} "
                f"(up to {percent}% on an item), approved without internet",
            )
            if reason is None:
                return [str(used)], []
            continue
        reason = approvals.use_for_sale(
            ref["request_id"],
            action=approvals.DISCOUNT,
            actor=seller,
            amount=priced.discount_total,
            percent=percent,
            sale_id=sale["id"],
            made_at=made_at,
        )
        if reason is None:
            return [str(ref["request_id"])], []
    return [], [
        _issue(
            "discount_over_limit",
            "high",
            discount_percent=str(percent),
            limit_percent=str(limit),
            discount_total=format_money(priced.discount_total, currency),
            reason=reason,
        )
    ]


@transaction.atomic
def resolve_seller(*, device, sender, claimed_id, sold_at):
    """Who made the sale (ADR-050). Returns (membership, issue or None).

    `sender` is the member whose sign-in pushed the event. A v2 event also names the seller:
    the member signed in on the device when the sale was made. The claim is accepted only if
    that member had signed in on THIS device before the sale (a device token was issued to
    them there), so a device cannot credit sales to someone who never used it. Otherwise the
    sale is credited to the sender and flagged for a manager; it is never refused.
    """
    if not claimed_id or str(claimed_id) == str(sender.pk):
        return sender, None
    claimed = Membership.objects.filter(pk=claimed_id).first()  # tenant-scoped
    signed_in_here = (
        claimed is not None
        and DeviceToken.objects.filter(
            device=device,
            membership=claimed,
            created_at__lte=sold_at + CLOCK_SKEW_ALLOWANCE,
        ).exists()
    )
    if signed_in_here:
        return claimed, None
    return sender, _issue(
        "seller_unverified",
        "high",
        claimed_seller_membership_id=str(claimed_id),
        credited_to_membership_id=str(sender.pk),
    )


def record_completed_sale(
    *,
    device,
    membership,
    sale,
    device_seq,
    device_created_at,
    received_at,
    inbox_event_id=None,
    shift_id=None,
):
    """Record a `sale.completed` payload. Returns (Sale, issues). Raises DomainError for
    structural problems, which reject the event.

    `membership` is the sender (whose sign-in pushed the event). The sale is credited to the
    seller named in the event when that can be verified (resolve_seller)."""
    if taken_anywhere(Sale, pk=sale["id"]):
        raise DomainError(
            "A different event already recorded this sale id.", code="sale_id_conflict"
        )

    register = org_selectors.get_register(sale["register_id"])
    if register is None:
        raise DomainError("Unknown register.", code="unknown_register")
    currency = orgs.primary_organisation().currency
    if sale["currency"] != currency:
        raise DomainError(
            f"Sale currency {sale['currency']} differs from the business currency {currency}.",
            code="currency_mismatch",
        )

    issues = []
    sender = membership
    membership, seller_issue = resolve_seller(
        device=device,
        sender=sender,
        claimed_id=sale.get("seller_membership_id"),
        sold_at=device_created_at,
    )
    if seller_issue:
        issues.append(seller_issue)

    # ---- lines: validate structure first, then compare prices
    lines = []
    for number, line in enumerate(sale["lines"], start=1):
        variant = catalogue.get_variant(line["variant_id"])
        if variant is None:
            raise DomainError(f"Line {number}: unknown product.", code="unknown_variant")
        quantity = validate_quantity(line["quantity"], allow_negative=False, allow_zero=False)
        unit_price = validate_money(line["unit_price"], currency, field=f"Line {number} price")
        version = None
        if line.get("price_version_id"):
            version = catalogue.get_price_version(line["price_version_id"])
            if version is not None and version.variant_id != variant.id:
                version = None
        allowed = acceptable_prices(variant, device_created_at)
        price_ok = version is not None and any(
            version.id == v.id and unit_price == v.amount for v in allowed
        )
        if not price_ok:
            expected = price_current_at(variant, device_created_at) or variant.current_price
            issues.append(
                _issue(
                    "price_mismatch",
                    "warning",
                    line_no=number,
                    variant_id=str(variant.id),
                    product=str(variant),
                    sold_at_price=format_money(unit_price, currency),
                    expected_price=format_money(expected.amount, currency) if expected else None,
                    price_version_id=line.get("price_version_id"),
                )
            )
        lines.append((number, line, variant, quantity, unit_price, version))

    # ---- payment: cash gives change; MoMo/card/bank are recorded, not verified (step 3.1)
    tenders = [
        (
            tender,
            validate_money(tender["amount"], currency, field=f"Payment {number} amount"),
        )
        for number, tender in enumerate(sale["tenders"], start=1)
    ]
    try:
        totals = calc.price_sale(
            [
                {"quantity": q, "unit_price": p, "discount": line.get("discount")}
                for _, line, _, q, p, _ in lines
            ],
            currency,
            sale.get("discount"),
        )
    except calc.DiscountError as exc:
        # The till runs the same rules (golden vectors), so this is a broken app, not a
        # cashier's mistake: the event is refused and kept on the device for review.
        raise DomainError(str(exc), code=exc.code) from exc
    payment = calc.allocate_tenders(
        totals.total, [(t["method"], amount) for t, amount in tenders], currency
    )
    tendered = payment.tendered

    client = sale["totals"]
    if (
        Decimal(client["subtotal"]) != totals.subtotal
        or Decimal(client["total"]) != totals.total
        or Decimal(client.get("discount_total", "0")) != totals.discount_total
    ):
        issues.append(
            _issue(
                "totals_mismatch",
                "warning",
                device_total=client["total"],
                server_total=format_money(totals.total, currency),
            )
        )
    if not payment.paid_in_full:
        issues.append(
            _issue(
                "payment_short",
                "high",
                total=format_money(totals.total, currency),
                tendered=format_money(tendered, currency),
            )
        )
    if payment.non_cash_over_total:
        # More was recorded by MoMo/card/bank than the sale cost; that cannot be given back
        # as change from the drawer. The till prevents this, so it points to an app or
        # entry problem worth a look.
        issues.append(
            _issue(
                "non_cash_overpaid",
                "warning",
                total=format_money(totals.total, currency),
                non_cash=format_money(payment.non_cash, currency),
            )
        )
    if not check(
        membership, "sales.sale.create", branch_id=register.branch_id, register_id=register.id
    ):
        issues.append(
            _issue(
                "permission_changed",
                "high",
                membership_id=str(membership.id),
                register_id=str(register.id),
                action="sale.completed",
            )
        )
    approval_ids, more = discount_issues(
        sale=sale,
        priced=totals,
        seller=membership,
        register=register,
        made_at=device_created_at,
        currency=currency,
        device=device,
        received_at=received_at,
    )
    issues.extend(more)
    if device.register_id and device.register_id != register.id:
        issues.append(
            _issue(
                "register_mismatch",
                "warning",
                device_register_id=str(device.register_id),
                sale_register_id=str(register.id),
            )
        )
    if device_created_at > received_at + CLOCK_SKEW_ALLOWANCE:
        issues.append(
            _issue(
                "clock_skew",
                "info",
                device_created_at=device_created_at.isoformat(),
                received_at=received_at.isoformat(),
            )
        )

    # ---- write the sale
    record = Sale.objects.create(
        id=sale["id"],
        branch_id=register.branch_id,
        register=register,
        device=device,
        membership=membership,
        receipt_no=sale["receipt_no"],
        device_seq=device_seq,
        currency=currency,
        subtotal=totals.subtotal,
        discount_total=totals.discount_total,
        sale_discount=_given(sale.get("discount"), totals.sale_discount),
        approval_ids=approval_ids,
        total=totals.total,
        tendered_total=tendered,
        change_total=payment.change,
        client_totals=client,
        device_created_at=device_created_at,
        server_received_at=received_at,
        inbox_event_id=inbox_event_id,
        shift_id=shift_id,
    )
    for (number, line, variant, quantity, unit_price, version), line_total, own, share, net in zip(
        lines,
        totals.line_totals,
        totals.line_discounts,
        totals.sale_discount_shares,
        totals.net_line_totals,
        strict=True,
    ):
        SaleLine.objects.create(
            id=line["id"],
            sale=record,
            line_no=number,
            variant=variant,
            product_name=line.get("name") or str(variant),
            quantity=quantity,
            unit_price=unit_price,
            price_version=version,
            line_total=line_total,
            discount=_given(line.get("discount"), own),
            sale_discount_share=share,
            net_total=net,
        )
    for (tender, amount), change in zip(tenders, payment.tender_changes, strict=True):
        cash = tender["method"] == SaleTender.Method.CASH
        verification = (
            SaleTender.Verification.NOT_REQUIRED
            if cash
            else SaleTender.Verification.NOT_APPLICABLE
            if tender["method"] == calc.CREDIT
            else SaleTender.Verification.RECORDED
        )
        reference = (tender.get("reference") or "").strip()
        attempt_id = tender.get("payment_attempt_id")
        if attempt_id:
            # Step 6.3 (§5.3): paid through the provider. Checked here, never trusted.
            verified, issue = _check_provider_payment(
                attempt_id, tender, amount - change, record, membership
            )
            if verified is not None:
                verification, reference = SaleTender.Verification.VERIFIED, verified.reference
            if issue:
                issues.append(issue)
        SaleTender.objects.create(
            id=tender["id"],
            sale=record,
            method=tender["method"],
            amount=amount,
            change=change,
            reference=reference,
            verification=verification,
            payment_attempt_id=attempt_id or None,
        )

    # ---- credit: what the customer now owes, in this same transaction (step 3.3)
    record.customer_version = None
    credit = sum((a for t, a in tenders if t["method"] == calc.CREDIT), Decimal("0"))
    customer_id = sale.get("customer_id")
    if credit > 0:
        _entry, credit_issues = customers.record_credit_sale(
            customer_id=customer_id,
            amount=credit,
            sale_id=record.id,
            receipt_no=record.receipt_no,
            actor=membership,
            device=device,
            branch_id=register.branch_id,
            register_id=register.id,
            occurred_at=device_created_at,
        )
        issues.extend(credit_issues)
        if not check(
            membership, "sales.credit.give", branch_id=register.branch_id, register_id=register.id
        ):
            issues.append(
                _issue(
                    "credit_not_allowed",
                    "high",
                    membership_id=str(membership.id),
                    customer_id=str(customer_id),
                    amount=format_money(credit, currency),
                )
            )
        record.customer_version = customers.get_customer(customer_id).server_version
    elif customer_id and customers.get_customer(customer_id) is None:
        # Only a name on a paid sale: keep the sale, drop the link, tell a manager.
        issues.append(_issue("unknown_customer", "info", customer_id=str(customer_id)))
        customer_id = None
    if customer_id:
        record.customer_id = customer_id
        record.save(update_fields=["customer_id", "updated_at"])

    # ---- stock: one ledger movement per line; flag each product that goes below zero
    lowest = OrderedDict()
    batches_on = inventory.batches_on()
    for number, line, variant, quantity, _price, _version in lines:
        if not variant.product.track_stock:
            continue
        parts = [(None, quantity)]
        if batches_on and inventory.tracks_batches(variant):
            hold_change_counter()  # levels are read under the lock movements take
            parts, problems = inventory.allocate_sale(
                variant=variant,
                branch=register.branch,
                quantity=quantity,
                named=[(b["batch_id"], Decimal(b["quantity"])) for b in line.get("batches", [])],
                sold_on=inventory.business_date(device_created_at),
            )
            for code, batch in problems:
                issues.append(
                    _issue(
                        code,
                        "high" if code == "expired_batch_sold" else "warning",
                        line_no=number,
                        variant_id=str(variant.id),
                        product=str(variant),
                        batch=batch.number if batch else None,
                        expiry_date=batch.expiry_date.isoformat() if batch else None,
                    )
                )
        for batch, amount in parts:
            _movement, level = inventory.record_movement(
                variant=variant,
                branch=register.branch,
                qty_delta=-amount,
                reason=StockMovement.Reason.SALE,
                actor=membership,
                source_type="sale",
                source_id=record.id,
                unit_cost=variant.cost_price,
                occurred_at=device_created_at,
                note=f"Receipt {record.receipt_no} line {number}",
                batch=batch,
            )
        lowest[variant.id] = (variant, level.on_hand)
    for variant, on_hand in lowest.values():
        if on_hand < 0:
            issues.append(
                _issue(
                    "negative_stock",
                    "warning",
                    variant_id=str(variant.id),
                    product=str(variant),
                    branch_id=str(register.branch_id),
                    on_hand=str(on_hand),
                )
            )

    audit.record(
        action="sale.recorded",
        target_type="sale",
        target_id=record.id,
        actor=membership,
        device=device,
        branch=register.branch_id,
        after={
            "receipt_no": record.receipt_no,
            "total": format_money(record.total, currency),
            "discount_total": format_money(record.discount_total, currency),
            "approval_ids": approval_ids,
            "lines": len(lines),
            "tenders": [t["method"] for t, _ in tenders],
            "customer_id": str(record.customer_id) if record.customer_id else None,
            "issues": [i["type"] for i in issues],
            "sent_by_membership_id": str(sender.pk) if sender.pk != membership.pk else None,
        },
    )
    return record, issues


# ---------------------------------------------------------------- voids and returns (4.4)

RETURN_CREATE = "sales.return.create"
REVERSAL_ACTIONS = {
    SaleReversal.Kind.VOID: "sales.void",
    SaleReversal.Kind.RETURN: "sales.refund",
}


def reversed_so_far(sale):
    """What earlier voids and returns took back from a sale: ({sale line id: quantity},
    {method: amount refunded})."""
    quantities = {
        row["sale_line_id"]: row["total"]
        for row in SaleReversalLine.objects.filter(reversal__sale=sale)
        .values("sale_line_id")
        .annotate(total=Sum("quantity"))
    }
    refunded = {
        row["method"]: row["total"]
        for row in SaleRefund.objects.filter(reversal__sale=sale)
        .values("method")
        .annotate(total=Sum("amount"))
    }
    return quantities, refunded


def _verification(method):
    if method == calc.CASH:
        return SaleTender.Verification.NOT_REQUIRED
    if method == calc.CREDIT:
        return SaleTender.Verification.NOT_APPLICABLE
    return SaleTender.Verification.RECORDED


def _approval_issues(
    *, kind, sale, data, actor, register, amount, made_at, currency, device=None, received_at=None
):
    """Was approval needed (D4), and does an approval the till names cover it? Returns
    (approval ids used, issues). Never refuses: a reversal that happened is recorded."""
    action = REVERSAL_ACTIONS[kind]
    own_minutes_ago = None
    if sale.membership_id == actor.pk:
        own_minutes_ago = max((made_at - sale.device_created_at).total_seconds(), 0) / 60
    policy = approvals.needs_approval(
        actor,
        action,
        amount=amount,
        branch_id=register.branch_id,
        register_id=register.id,
        own_minutes_ago=own_minutes_ago,
    )
    if policy is None:
        return [], []
    reason = "no_approval"
    for ref in data.get("approvals") or []:
        if ref.get("action") != action:
            continue
        if ref.get("offline"):  # signed by a manager on a till without internet (step 4.5)
            word = "Void" if kind == SaleReversal.Kind.VOID else "Return"
            used, reason = approvals.use_offline(
                ref,
                action=action,
                actor=actor,
                requested_by=data.get("recorded_by_membership_id") or actor.pk,
                amount=amount,
                currency=currency,
                target_type="sale",
                target_id=sale.id,
                record_id=data["id"],
                made_at=made_at,
                received_at=received_at or made_at,
                device=device,
                branch_id=register.branch_id,
                register_id=register.id,
                summary=f"{word} of receipt {sale.receipt_no}: refund "
                f"{format_money(amount, currency)}, approved without internet",
            )
            if reason is None:
                return [str(used)], []
            continue
        reason = approvals.use_for_event(
            ref["request_id"],
            action=action,
            actor=actor,
            amount=amount,
            target_type="sale",
            target_id=sale.id,
            made_at=made_at,
        )
        if reason is None:
            return [str(ref["request_id"])], []
    return [], [
        _issue(
            "reversal_not_approved",
            "high",
            reversal=kind,
            sale_id=str(sale.id),
            receipt_no=sale.receipt_no,
            amount=format_money(amount, currency),
            reason=reason,
        )
    ]


def record_reversal(
    *,
    kind,
    device,
    membership,
    data,
    device_seq,
    device_created_at,
    received_at,
    inbox_event_id=None,
    shift_id=None,
):
    """Record a `sale.voided` or `sale.returned` payload (step 4.4, doc 16 §4.3). Returns
    (SaleReversal, issues).

    Like a sale, a reversal that happened on a till is always recorded: returning more than
    is left (two offline tills), refunding more than was paid, or doing it without the
    approval it needed become flags for a manager, and stock and money are shown as they
    really moved. Only a malformed event is refused: an unknown sale, register or line, more
    than a line sold in one return, or a credit refund on a sale with no customer."""
    if taken_anywhere(SaleReversal, pk=data["id"]):
        raise DomainError(
            "A different event already recorded this void or return.",
            code="reversal_id_conflict",
        )
    sale = Sale.objects.select_for_update().filter(pk=data["sale_id"]).first()
    if sale is None:
        raise DomainError("The sale being reversed is not on the server.", code="unknown_sale")
    register = org_selectors.get_register(data["register_id"])
    if register is None:
        raise DomainError("Unknown register.", code="unknown_register")
    currency = sale.currency
    if data["currency"] != currency:
        raise DomainError(
            f"Currency {data['currency']} differs from the sale's currency {currency}.",
            code="currency_mismatch",
        )

    issues = []
    actor, actor_issue = resolve_seller(
        device=device,
        sender=membership,
        claimed_id=data.get("recorded_by_membership_id"),
        sold_at=device_created_at,
    )
    if actor_issue:
        issues.append(actor_issue)

    # ---- what comes back
    sale_lines = list(sale.lines.select_related("variant__product").order_by("line_no"))
    index_of = {str(line.id): i for i, line in enumerate(sale_lines)}
    already_by_line, refunded_before = reversed_so_far(sale)
    already = [already_by_line.get(line.id, Decimal(0)) for line in sale_lines]
    if kind == SaleReversal.Kind.VOID:
        items = [
            {"line": i, "quantity": line.quantity, "restock": True, "id": None}
            for i, line in enumerate(sale_lines)
        ]
    else:
        items = []
        for entry in data["lines"]:
            index = index_of.get(str(entry["sale_line_id"]))
            if index is None:
                raise DomainError(
                    "A returned item is not a line of this sale.", code="invalid_return"
                )
            items.append(
                {
                    "line": index,
                    "quantity": validate_quantity(entry["quantity"], allow_zero=False),
                    "restock": entry.get("restock", True),
                    "id": entry["id"],
                }
            )
    try:
        priced = calc.return_amounts(
            [{"quantity": line.quantity, "net_total": line.net_total} for line in sale_lines],
            already,
            items,
            currency,
        )
    except calc.ReturnError as exc:
        raise DomainError(str(exc), code=exc.code) from exc
    for item in items:
        line = sale_lines[item["line"]]
        before = already[item["line"]]
        if before + item["quantity"] > line.quantity:
            issues.append(
                _issue(
                    "over_return",
                    "high",
                    sale_id=str(sale.id),
                    receipt_no=sale.receipt_no,
                    line_no=line.line_no,
                    variant_id=str(line.variant_id),
                    product=line.product_name,
                    sold=str(line.quantity),
                    already_returned=str(before),
                    returned_now=str(item["quantity"]),
                )
            )

    # ---- the money
    refunds = []
    for number, refund in enumerate(data["refunds"], start=1):
        amount = validate_money(refund["amount"], currency, field=f"Refund {number} amount")
        if refund["method"] == calc.CREDIT and not sale.customer_id:
            raise DomainError(
                "A refund to the customer's debt needs a sale with a customer.",
                code="invalid_refund",
            )
        refunds.append((refund, amount))
    refund_total = priced.refund_total
    given = sum((a for _, a in refunds), Decimal(0))
    client_total = Decimal(data["totals"]["refund_total"])
    if given != refund_total or client_total != refund_total:
        issues.append(
            _issue(
                "refund_mismatch",
                "warning",
                sale_id=str(sale.id),
                device_total=data["totals"]["refund_total"],
                refunded=format_money(given, currency),
                server_total=format_money(refund_total, currency),
            )
        )
    paid = calc.paid_by_method(
        [{"method": t.method, "amount": t.amount, "change": t.change} for t in sale.tenders.all()],
        currency,
    )
    checked = calc.refund_check(
        paid, refunded_before, [{"method": r["method"], "amount": a} for r, a in refunds], currency
    )
    if checked["over"]:
        issues.append(
            _issue(
                "over_refund",
                "high",
                sale_id=str(sale.id),
                receipt_no=sale.receipt_no,
                over=checked["over"],
                left_to_refund=checked["remaining"]["total"],
                refunded_now=format_money(given, currency),
            )
        )

    if not check(actor, RETURN_CREATE, branch_id=register.branch_id, register_id=register.id):
        issues.append(
            _issue(
                "permission_changed",
                "high",
                membership_id=str(actor.id),
                register_id=str(register.id),
                action=f"sale.{'voided' if kind == SaleReversal.Kind.VOID else 'returned'}",
            )
        )
    approval_ids, more = _approval_issues(
        kind=kind,
        sale=sale,
        data=data,
        actor=actor,
        register=register,
        amount=max(refund_total, given),
        made_at=device_created_at,
        currency=currency,
        device=device,
        received_at=received_at,
    )
    issues.extend(more)
    if device.register_id and device.register_id != register.id:
        issues.append(
            _issue(
                "register_mismatch",
                "warning",
                device_register_id=str(device.register_id),
                sale_register_id=str(register.id),
            )
        )

    # ---- write it
    record = SaleReversal.objects.create(
        id=data["id"],
        sale=sale,
        kind=kind,
        branch_id=register.branch_id,
        register=register,
        device=device,
        membership=actor,
        receipt_no=data["receipt_no"],
        device_seq=device_seq,
        currency=currency,
        refund_total=refund_total,
        reason=data["reason"].strip()[:200],
        approval_ids=approval_ids,
        shift_id=shift_id,
        client_totals=data["totals"],
        device_created_at=device_created_at,
        server_received_at=received_at,
        inbox_event_id=inbox_event_id,
    )
    for item, amount in zip(items, priced.line_amounts, strict=True):
        line = sale_lines[item["line"]]
        SaleReversalLine.objects.create(
            **({"id": item["id"]} if item["id"] else {}),
            reversal=record,
            sale_line=line,
            quantity=item["quantity"],
            amount=amount,
            restock=item["restock"],
        )
    # Step 6.4: a refund through the provider is sent only if the approval rules were met
    # and nothing about the reversal itself needs a manager first.
    held = {"reversal_not_approved", "permission_changed", "over_refund", "refund_mismatch"}
    approved = not any(i["type"] in held for i in issues)
    for refund, amount in refunds:
        attempt_id = refund.get("payment_attempt_id")
        SaleRefund.objects.create(
            id=refund["id"],
            reversal=record,
            method=refund["method"],
            amount=amount,
            reference=(refund.get("reference") or "").strip(),
            verification=_verification(refund["method"]),
            payment_attempt_id=attempt_id or None,
        )
        if attempt_id:
            sent, problem = payments.refund_for_reversal(
                attempt_id,
                sale_id=sale.id,
                reversal_id=record.id,
                sale_refund_id=refund["id"],
                method=refund["method"],
                amount=amount,
                reason=f"{record.receipt_no}: {record.reason}",
                actor=actor,
                approved=approved,
                approval_ids=approval_ids,
            )
            if problem:
                issues.append(
                    _issue(
                        "provider_refund_problem",
                        "high",
                        payment_attempt_id=str(attempt_id),
                        receipt_no=record.receipt_no,
                        amount=format_money(amount, currency),
                        reason=f"{problem} Give the money back another way.",
                    )
                )

    # ---- a credit refund takes the items off what the customer owes (D6)
    record.customer_version = None
    on_credit = sum((a for r, a in refunds if r["method"] == calc.CREDIT), Decimal(0))
    if on_credit > 0:
        _entry, credit_issues = customers.record_refund(
            customer_id=sale.customer_id,
            amount=on_credit,
            sale_id=sale.id,
            receipt_no=record.receipt_no,
            actor=actor,
            device=device,
            branch_id=register.branch_id,
            register_id=register.id,
            occurred_at=device_created_at,
        )
        issues.extend(credit_issues)
        record.customer_version = customers.get_customer(sale.customer_id).server_version

    # ---- stock: back on the shelf, or back and written off, at the till's branch
    for item in items:
        line = sale_lines[item["line"]]
        if not line.variant.product.track_stock:
            continue
        common = {
            "variant": line.variant,
            "branch": register.branch,
            "actor": actor,
            "source_type": kind,
            "source_id": record.id,
            "unit_cost": line.variant.cost_price,
            "occurred_at": device_created_at,
        }
        note = f"Receipt {sale.receipt_no} line {line.line_no} ({record.receipt_no})"
        hold_change_counter()
        parts = inventory.return_parts(
            sale_id=sale.id,
            reversal_ids=list(SaleReversal.objects.filter(sale=sale).values_list("id", flat=True)),
            variant=line.variant,
            quantity=item["quantity"],
        )
        for batch, amount in parts:
            inventory.record_movement(
                qty_delta=amount,
                reason=StockMovement.Reason.RETURN,
                note=note,
                batch=batch,
                **common,
            )
            expired = batch is not None and batch.expiry_date < inventory.business_date(
                device_created_at
            )
            if not item["restock"] or expired:  # expired goods never go back on the shelf
                inventory.record_movement(
                    qty_delta=-amount,
                    reason=StockMovement.Reason.WRITE_OFF,
                    note=f"{note}: written off",
                    batch=batch,
                    **common,
                )

    audit.record(
        action=f"sale.{'voided' if kind == SaleReversal.Kind.VOID else 'returned'}",
        target_type="sale",
        target_id=sale.id,
        actor=actor,
        device=device,
        branch=register.branch_id,
        reason=record.reason,
        after={
            "reversal_id": str(record.id),
            "receipt_no": record.receipt_no,
            "refund_total": format_money(refund_total, currency),
            "refunds": {r["method"]: format_money(a, currency) for r, a in refunds},
            "lines": [
                {
                    "line_no": sale_lines[i["line"]].line_no,
                    "quantity": str(i["quantity"]),
                    "restock": i["restock"],
                }
                for i in items
            ],
            "approval_ids": approval_ids,
            "issues": [i["type"] for i in issues],
        },
    )
    return record, issues
