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

from apps.accounts.models import DeviceToken, Membership
from apps.audit import services as audit
from apps.catalogue import selectors as catalogue
from apps.catalogue.models import PriceVersion
from apps.customers import services as customers
from apps.inventory import services as inventory
from apps.inventory.models import StockMovement
from apps.organisations import selectors as org_selectors
from apps.organisations import services as orgs
from apps.platform_core.errors import DomainError
from apps.platform_core.money import format_money, validate_money, validate_quantity
from apps.platform_core.policy import check

from . import calc
from .models import Sale, SaleLine, SaleTender

CLOCK_SKEW_ALLOWANCE = timedelta(minutes=5)


def _issue(kind, severity, **details):
    return {"type": kind, "severity": severity, "details": details}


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
):
    """Record a `sale.completed` payload. Returns (Sale, issues). Raises DomainError for
    structural problems, which reject the event.

    `membership` is the sender (whose sign-in pushed the event). The sale is credited to the
    seller named in the event when that can be verified (resolve_seller)."""
    if Sale.objects.filter(pk=sale["id"]).exists():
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
                    product=variant.product.name,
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
    totals = calc.compute([(q, p) for _, _, _, q, p, _ in lines], Decimal("0"), currency)
    payment = calc.allocate_tenders(
        totals.total, [(t["method"], amount) for t, amount in tenders], currency
    )
    tendered = payment.tendered

    client = sale["totals"]
    if Decimal(client["subtotal"]) != totals.subtotal or Decimal(client["total"]) != totals.total:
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
            )
        )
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
        total=totals.total,
        tendered_total=tendered,
        change_total=payment.change,
        client_totals=client,
        device_created_at=device_created_at,
        server_received_at=received_at,
        inbox_event_id=inbox_event_id,
    )
    for (number, line, variant, quantity, unit_price, version), line_total in zip(
        lines, totals.line_totals, strict=True
    ):
        SaleLine.objects.create(
            id=line["id"],
            sale=record,
            line_no=number,
            variant=variant,
            product_name=line.get("name") or variant.product.name,
            quantity=quantity,
            unit_price=unit_price,
            price_version=version,
            line_total=line_total,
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
        SaleTender.objects.create(
            id=tender["id"],
            sale=record,
            method=tender["method"],
            amount=amount,
            change=change,
            reference=(tender.get("reference") or "").strip(),
            verification=verification,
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
    for number, _line, variant, quantity, _price, _version in lines:
        if not variant.product.track_stock:
            continue
        _movement, level = inventory.record_movement(
            variant=variant,
            branch=register.branch,
            qty_delta=-quantity,
            reason=StockMovement.Reason.SALE,
            actor=membership,
            source_type="sale",
            source_id=record.id,
            unit_cost=variant.cost_price,
            occurred_at=device_created_at,
            note=f"Receipt {record.receipt_no} line {number}",
        )
        lowest[variant.id] = (variant, level.on_hand)
    for variant, on_hand in lowest.values():
        if on_hand < 0:
            issues.append(
                _issue(
                    "negative_stock",
                    "warning",
                    variant_id=str(variant.id),
                    product=variant.product.name,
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
            "lines": len(lines),
            "tenders": [t["method"] for t, _ in tenders],
            "customer_id": str(record.customer_id) if record.customer_id else None,
            "issues": [i["type"] for i in issues],
            "sent_by_membership_id": str(sender.pk) if sender.pk != membership.pk else None,
        },
    )
    return record, issues
