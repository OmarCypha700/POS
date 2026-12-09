"""Customer commands (step 3.3, doc 13 §4.3).

Rules that protect money:
- Every change to what a customer owes is a ledger entry, written in the same transaction
  as the balance projection (and, for credit sales, as the sale itself).
- Nothing that happened on a device is refused for a business-rule reason: an overpayment,
  a duplicate phone number, a credit limit or a plan limit becomes an issue for a manager.
"""

import re

from django.db import transaction
from django.utils import timezone

from apps.audit import services as audit
from apps.organisations import services as orgs
from apps.platform_core.errors import ConflictError, DomainError
from apps.platform_core.models import next_change_seq, taken_anywhere
from apps.platform_core.money import format_money, validate_money
from apps.subscriptions import services as subscriptions

from .models import Customer, CustomerLedgerEntry

DETAIL_FIELDS = ["name", "phone", "credit_limit", "is_active"]
_PHONE_JUNK = re.compile(r"[\s\-().]")


def _issue(kind, severity, **details):
    return {"type": kind, "severity": severity, "details": details}


def _currency():
    return orgs.primary_organisation().currency


def normalise_phone(phone):
    """Keep digits and a leading +; spaces, dashes, dots and brackets go. None if empty.
    Must match frontend src/offline/customers/customers.js `normalisePhone`."""
    text = _PHONE_JUNK.sub("", str(phone or "").strip())
    if not text:
        return None
    if not re.fullmatch(r"\+?\d{3,20}", text):
        raise DomainError("Enter the phone number with digits only.", code="invalid_phone")
    return text


def _clean_name(name):
    name = " ".join(str(name or "").split())
    if not name:
        raise DomainError("Enter the customer's name.", code="validation_error")
    return name


def _snapshot(customer):
    data = audit.snapshot(customer, ["name", "phone", "is_active"])
    data["credit_limit"] = format_money(customer.credit_limit, _currency())
    return data


def get_customer(customer_id, *, lock=False):
    qs = Customer.objects.select_for_update() if lock else Customer.objects
    return qs.filter(pk=customer_id).first()


def duplicates_of(customer):
    if not customer.phone:
        return []
    return list(
        Customer.objects.filter(phone=customer.phone, is_active=True).exclude(pk=customer.pk)
    )


@transaction.atomic
def create_customer(*, actor, customer_id, name, phone=None, credit_limit=None, device=None):
    """Create a customer made on a device. Returns (customer, issues). Raises DomainError
    only for malformed data or an id already used."""
    if taken_anywhere(Customer, pk=customer_id):
        raise DomainError(
            "A different event already created a customer with this id.",
            code="customer_id_conflict",
        )
    currency = _currency()
    customer = Customer(
        id=customer_id,
        name=_clean_name(name),
        phone=normalise_phone(phone),
        credit_limit=(
            None
            if credit_limit in (None, "")
            else validate_money(credit_limit, currency, field="Credit limit")
        ),
        created_on_device=device,
        created_by_membership_id=getattr(actor, "pk", None),
    )
    issues = []
    allowed = subscriptions.limit("limits.customers")
    active = Customer.objects.filter(is_active=True).count()
    if allowed is not None and active >= allowed:
        # Made on a device, possibly offline: kept, and the owner is told (doc 13 §4.3).
        issues.append(
            _issue("plan_limit_exceeded", "info", limit="limits.customers", allowed=allowed)
        )
    customer.save()
    others = duplicates_of(customer)
    if others:
        issues.append(
            _issue(
                "possible_duplicate_customer",
                "warning",
                customer_id=str(customer.id),
                name=customer.name,
                phone=customer.phone,
                same_phone=[{"id": str(o.id), "name": o.name} for o in others],
            )
        )
    audit.record(
        action="customer.created",
        target_type="customer",
        target_id=customer.id,
        actor=actor,
        device=device,
        after=_snapshot(customer),
    )
    return customer, issues


@transaction.atomic
def update_customer(customer, *, actor, details_version, **changes):
    """Edit details online. `details_version` is the version the editor saw; if someone else
    changed the details since, the edit is refused so nothing is silently overwritten."""
    unknown = set(changes) - set(DETAIL_FIELDS)
    if unknown:
        raise DomainError(f"Unknown fields: {sorted(unknown)}", code="validation_error")
    customer = get_customer(customer.pk, lock=True)
    if details_version != customer.details_version:
        raise ConflictError(
            "Someone else changed this customer. Reload and try again.",
            code="stale_customer",
            extra={"details_version": customer.details_version},
        )
    before = _snapshot(customer)
    if "name" in changes:
        changes["name"] = _clean_name(changes["name"])
    if "phone" in changes:
        changes["phone"] = normalise_phone(changes["phone"])
    if "credit_limit" in changes and changes["credit_limit"] is not None:
        changes["credit_limit"] = validate_money(
            changes["credit_limit"], _currency(), field="Credit limit"
        )
    for field, value in changes.items():
        setattr(customer, field, value)
    after = _snapshot(customer)
    if after != before:
        customer.details_version += 1
        customer.save()
        audit.record(
            action="customer.updated",
            target_type="customer",
            target_id=customer.id,
            actor=actor,
            before=before,
            after=after,
        )
    return customer


def _post(customer, *, kind, amount, actor, occurred_at, **fields):
    """Append a ledger entry and move the balance with it. `customer` must be locked."""
    customer.balance = customer.balance + amount
    entry = CustomerLedgerEntry.objects.create(
        customer=customer,
        seq=next_change_seq(),
        kind=kind,
        amount=amount,
        balance_after=customer.balance,
        currency=_currency(),
        membership=actor,
        occurred_at=occurred_at,
        recorded_at=timezone.now(),
        **fields,
    )
    customer.save(update_fields=["balance", "updated_at"])
    return entry


@transaction.atomic
def record_credit_sale(
    *, customer_id, amount, sale_id, receipt_no, actor, device, branch_id, register_id, occurred_at
):
    """Add a credit sale to what the customer owes. Called by sales, inside the sale's own
    transaction. Returns (entry, issues). Raises DomainError for an unknown customer."""
    customer = get_customer(customer_id, lock=True)
    if customer is None:
        raise DomainError("The sale is on credit to an unknown customer.", code="unknown_customer")
    issues = []
    entry = _post(
        customer,
        kind=CustomerLedgerEntry.Kind.CREDIT_SALE,
        amount=amount,
        actor=actor,
        occurred_at=occurred_at,
        sale_id=sale_id,
        receipt_no=receipt_no,
        method="credit",
        device=device,
        branch_id=branch_id,
        register_id=register_id,
    )
    currency = entry.currency
    if customer.credit_limit is not None and customer.balance > customer.credit_limit:
        issues.append(
            _issue(
                "credit_limit_exceeded",
                "warning",
                customer_id=str(customer.id),
                customer=customer.name,
                credit_limit=format_money(customer.credit_limit, currency),
                balance=format_money(customer.balance, currency),
            )
        )
    if not customer.is_active:
        issues.append(
            _issue(
                "archived_customer_used",
                "info",
                customer_id=str(customer.id),
                customer=customer.name,
            )
        )
    return entry, issues


@transaction.atomic
def record_refund(
    *, customer_id, amount, sale_id, receipt_no, actor, device, branch_id, register_id, occurred_at
):
    """Items returned from a credit sale take their value off what the customer owes (step
    4.4, D6). Called by sales inside the return's own transaction. Returns (entry, issues).
    If the customer had already paid, the balance goes below zero: the shop holds money for
    them, and a manager is told (no store credit)."""
    customer = get_customer(customer_id, lock=True)
    if customer is None:
        raise DomainError("The refund is to an unknown customer.", code="unknown_customer")
    owed_before = customer.balance
    entry = _post(
        customer,
        kind=CustomerLedgerEntry.Kind.REFUND,
        amount=-amount,
        actor=actor,
        occurred_at=occurred_at,
        sale_id=sale_id,
        receipt_no=receipt_no,
        method="credit",
        device=device,
        branch_id=branch_id,
        register_id=register_id,
    )
    issues = []
    if customer.balance < 0:
        currency = entry.currency
        issues.append(
            _issue(
                "customer_overpaid",
                "warning",
                customer_id=str(customer.id),
                customer=customer.name,
                owed=format_money(max(owed_before, 0), currency),
                paid=format_money(amount, currency),
                held_for_customer=format_money(-customer.balance, currency),
            )
        )
    return entry, issues


@transaction.atomic
def record_payment(*, payment, actor, device, register, occurred_at, shift_id=None):
    """Record a `customer.payment_recorded` payload. Returns (entry, issues)."""
    currency = _currency()
    if payment["currency"] != currency:
        raise DomainError(
            f"Payment currency {payment['currency']} differs from the business "
            f"currency {currency}.",
            code="currency_mismatch",
        )
    if CustomerLedgerEntry.objects.filter(payment_id=payment["id"]).exists():
        raise DomainError(
            "A different event already recorded this payment id.", code="payment_id_conflict"
        )
    customer = get_customer(payment["customer_id"], lock=True)
    if customer is None:
        raise DomainError("Payment from an unknown customer.", code="unknown_customer")
    amount = validate_money(payment["amount"], currency, field="Payment amount")
    if amount <= 0:
        raise DomainError("A payment must be more than zero.", code="invalid_amount")

    owed_before = customer.balance
    entry = _post(
        customer,
        kind=CustomerLedgerEntry.Kind.PAYMENT,
        amount=-amount,
        actor=actor,
        occurred_at=occurred_at,
        payment_id=payment["id"],
        receipt_no=payment["receipt_no"],
        method=payment["method"],
        reference=(payment.get("reference") or "").strip(),
        verification=(
            CustomerLedgerEntry.Verification.NOT_REQUIRED
            if payment["method"] == "cash"
            else CustomerLedgerEntry.Verification.RECORDED
        ),
        device=device,
        branch_id=register.branch_id if register else None,
        register=register,
        shift_id=shift_id,
    )
    issues = []
    if customer.balance < 0:
        issues.append(
            _issue(
                "customer_overpaid",
                "warning",
                customer_id=str(customer.id),
                customer=customer.name,
                owed=format_money(max(owed_before, 0), currency),
                paid=format_money(amount, currency),
                held_for_customer=format_money(-customer.balance, currency),
            )
        )
    audit.record(
        action="customer.payment_recorded",
        target_type="customer",
        target_id=customer.id,
        actor=actor,
        device=device,
        branch=entry.branch_id,
        after={
            "payment_id": str(payment["id"]),
            "receipt_no": entry.receipt_no,
            "method": entry.method,
            "amount": format_money(amount, currency),
            "balance_after": format_money(customer.balance, currency),
        },
    )
    return entry, issues
