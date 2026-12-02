"""Expense commands (step 3.4).

Like sales, an expense recorded on a device is never refused for a business-rule reason:
an unknown category or a missing permission becomes an issue for a manager. Only a
malformed or contradictory event (wrong currency, id already used) is rejected.
"""

from django.db import transaction
from django.utils import timezone

from apps.audit import services as audit
from apps.organisations import services as orgs
from apps.platform_core.errors import ConflictError, DomainError
from apps.platform_core.money import format_money, validate_money

from .models import Expense, ExpenseCategory

CATEGORY_FIELDS = ["name", "sort_order", "is_active"]
MAX_CATEGORIES = 50
# Offered to every new business; owners rename, reorder or archive them.
DEFAULT_CATEGORIES = ["Transport", "Utilities", "Rent", "Shop supplies", "Wages", "Other"]
METHODS = ("cash", "momo", "card", "bank_transfer")


def _issue(kind, severity, **details):
    return {"type": kind, "severity": severity, "details": details}


def _currency():
    return orgs.primary_organisation().currency


def business_currency():
    return _currency()


# ---------------------------------------------------------------- categories


def _clean_name(name):
    name = " ".join(str(name or "").split())
    if not name:
        raise DomainError("Enter a category name.", code="validation_error")
    return name


def _ensure_unique_name(name, exclude_id=None):
    qs = ExpenseCategory.objects.filter(name__iexact=name)
    if exclude_id:
        qs = qs.exclude(pk=exclude_id)
    if qs.exists():
        raise ConflictError(
            f"There is already an expense category called '{name}'.", code="duplicate_category"
        )


@transaction.atomic
def create_category(*, actor, name, sort_order=None):
    if ExpenseCategory.objects.count() >= MAX_CATEGORIES:
        raise DomainError(
            f"A business can have up to {MAX_CATEGORIES} expense categories.",
            code="too_many_categories",
        )
    name = _clean_name(name)
    _ensure_unique_name(name)
    if sort_order is None:
        last = (
            ExpenseCategory.objects.order_by("-sort_order")
            .values_list("sort_order", flat=True)
            .first()
        )
        sort_order = 0 if last is None else last + 1
    category = ExpenseCategory.objects.create(name=name, sort_order=sort_order)
    audit.record(
        action="expense_category.created",
        target_type="expense_category",
        target_id=category.id,
        actor=actor,
        after=audit.snapshot(category, CATEGORY_FIELDS),
    )
    return category


@transaction.atomic
def update_category(category, *, actor, **changes):
    """Rename, reorder or archive. Archived categories are hidden when recording; old
    expenses keep them."""
    unknown = set(changes) - set(CATEGORY_FIELDS)
    if unknown:
        raise DomainError(f"Unknown fields: {sorted(unknown)}", code="validation_error")
    before = audit.snapshot(category, CATEGORY_FIELDS)
    if "name" in changes:
        changes["name"] = _clean_name(changes["name"])
        _ensure_unique_name(changes["name"], exclude_id=category.id)
    for field, value in changes.items():
        setattr(category, field, value)
    after = audit.snapshot(category, CATEGORY_FIELDS)
    if after != before:
        category.save()
        audit.record(
            action="expense_category.updated",
            target_type="expense_category",
            target_id=category.id,
            actor=actor,
            before=before,
            after=after,
        )
    return category


def create_default_categories(*, actor):
    for name in DEFAULT_CATEGORIES:
        create_category(actor=actor, name=name)


# ---------------------------------------------------------------- expenses


@transaction.atomic
def record_expense(*, expense, actor, device, register, branch_id, occurred_at):
    """Record an `expense.recorded` payload. Returns (expense, issues)."""
    currency = _currency()
    if expense["currency"] != currency:
        raise DomainError(
            f"Expense currency {expense['currency']} differs from the business "
            f"currency {currency}.",
            code="currency_mismatch",
        )
    if Expense.all_tenants.filter(pk=expense["id"]).exists():
        # Any tenant: ids are global, and naming another business's record must not leak it.
        raise DomainError(
            "A different event already recorded an expense with this id.",
            code="expense_id_conflict",
        )
    if expense["method"] not in METHODS:
        raise DomainError(f"Unknown method {expense['method']}.", code="invalid_method")
    amount = validate_money(expense["amount"], currency, field="Expense amount")
    if amount <= 0:
        raise DomainError("An expense must be more than zero.", code="invalid_amount")

    issues = []
    category = None
    if expense.get("category_id"):
        # Archived categories are fine (chosen before the device heard); unknown ones are not
        # guessed: the expense is kept without a category and a manager is told.
        category = ExpenseCategory.objects.filter(pk=expense["category_id"]).first()
        if category is None:
            issues.append(
                _issue(
                    "unknown_expense_category",
                    "info",
                    expense_id=str(expense["id"]),
                    category_id=str(expense["category_id"]),
                )
            )

    record = Expense.objects.create(
        id=expense["id"],
        category=category,
        amount=amount,
        currency=currency,
        method=expense["method"],
        reference=(expense.get("reference") or "").strip(),
        verification=(
            Expense.Verification.NOT_REQUIRED
            if expense["method"] == "cash"
            else Expense.Verification.RECORDED
        ),
        note=(expense.get("note") or "").strip(),
        branch_id=branch_id,
        register=register,
        device=device,
        membership=actor,
        occurred_at=occurred_at,
        recorded_at=timezone.now(),
    )
    audit.record(
        action="expense.recorded",
        target_type="expense",
        target_id=record.id,
        actor=actor,
        device=device,
        branch=branch_id,
        after={
            "amount": format_money(amount, currency),
            "method": record.method,
            "category": category.name if category else None,
            "note": record.note,
        },
    )
    return record, issues
