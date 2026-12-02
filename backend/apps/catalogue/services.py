"""Catalogue commands. Each change is audited in the same transaction; product count is a
plan limit (limits.products)."""

from django.db import transaction
from django.utils import timezone

from apps.audit import services as audit
from apps.organisations import services as orgs
from apps.platform_core.errors import ConflictError, DomainError
from apps.platform_core.money import format_money, validate_money
from apps.subscriptions import services as subscriptions

from .models import Barcode, Category, PriceVersion, Product, Variant

PRODUCT_FIELDS = ["name", "description", "unit", "track_stock", "is_active", "category_id"]
CATEGORY_FIELDS = ["name", "sort_order", "is_active"]
MAX_CATEGORIES = 100  # one level, shown as buttons on the till (doc 13 D10)


def _currency():
    return orgs.primary_organisation().currency


# ---------------------------------------------------------------- categories


def _clean_category_name(name):
    name = " ".join(str(name or "").split())
    if not name:
        raise DomainError("Enter a category name.", code="validation_error")
    return name


def _ensure_unique_category_name(name, exclude_id=None):
    qs = Category.objects.filter(name__iexact=name)
    if exclude_id:
        qs = qs.exclude(pk=exclude_id)
    if qs.exists():
        raise ConflictError(
            f"There is already a category called '{name}'.", code="duplicate_category"
        )


@transaction.atomic
def create_category(*, actor, name, sort_order=None):
    if Category.objects.count() >= MAX_CATEGORIES:
        raise DomainError(
            f"A business can have up to {MAX_CATEGORIES} categories.", code="too_many_categories"
        )
    name = _clean_category_name(name)
    _ensure_unique_category_name(name)
    if sort_order is None:  # new categories go last
        last = Category.objects.order_by("-sort_order").values_list("sort_order", flat=True).first()
        sort_order = 0 if last is None else last + 1
    category = Category.objects.create(name=name, sort_order=sort_order)
    audit.record(
        action="category.created",
        target_type="category",
        target_id=category.id,
        actor=actor,
        after=audit.snapshot(category, CATEGORY_FIELDS),
    )
    return category


@transaction.atomic
def update_category(category, *, actor, **changes):
    """Rename, reorder or archive. Archiving only hides it on tills; its products keep the
    link and stay for sale under "All"."""
    unknown = set(changes) - set(CATEGORY_FIELDS)
    if unknown:
        raise DomainError(f"Unknown fields: {sorted(unknown)}", code="validation_error")
    before = audit.snapshot(category, CATEGORY_FIELDS)
    if "name" in changes:
        changes["name"] = _clean_category_name(changes["name"])
        _ensure_unique_category_name(changes["name"], exclude_id=category.id)
    for field, value in changes.items():
        setattr(category, field, value)
    after = audit.snapshot(category, CATEGORY_FIELDS)
    if after != before:
        category.save()
        audit.record(
            action="category.updated",
            target_type="category",
            target_id=category.id,
            actor=actor,
            before=before,
            after=after,
        )
    return category


def _resolve_category(category_id):
    """None, or an ACTIVE category of this business (tenant-scoped lookup)."""
    if not category_id:
        return None
    category = Category.objects.filter(pk=category_id, is_active=True).first()
    if category is None:
        raise DomainError("Unknown or archived category.", code="unknown_category")
    return category


# ---------------------------------------------------------------- products


def default_variant(product):
    return Variant.objects.select_related("current_price").get(product=product, is_default=True)


def _product_snapshot(product, variant):
    data = audit.snapshot(product, PRODUCT_FIELDS)
    data.update(
        sku=variant.sku,
        cost_price=format_money(variant.cost_price, _currency()),
        barcodes=sorted(
            Barcode.objects.filter(variant=variant, is_active=True).values_list("code", flat=True)
        ),
    )
    return data


def _ensure_unique_sku(sku, exclude_variant_id=None):
    if not sku:
        return
    qs = Variant.objects.filter(sku=sku)
    if exclude_variant_id:
        qs = qs.exclude(pk=exclude_variant_id)
    if qs.exists():
        raise ConflictError(
            f"SKU '{sku}' is already used by another product.", code="duplicate_sku"
        )


def set_barcodes(variant, codes):
    """Make `codes` the variant's active barcodes. Codes are reused, never deleted."""
    codes = [c.strip() for c in codes if c and c.strip()]
    if len(set(codes)) != len(codes):
        raise DomainError("The same barcode is listed twice.", code="duplicate_barcode")
    for code in codes:
        existing = Barcode.objects.filter(code=code).first()
        if existing is None:
            Barcode.objects.create(variant=variant, code=code)
        elif existing.variant_id != variant.id and existing.is_active:
            raise ConflictError(
                f"Barcode '{code}' is already used by another product.", code="duplicate_barcode"
            )
        elif existing.variant_id != variant.id or not existing.is_active:
            existing.variant = variant
            existing.is_active = True
            existing.save()
    for barcode in Barcode.objects.filter(variant=variant, is_active=True).exclude(code__in=codes):
        barcode.is_active = False
        barcode.save()


@transaction.atomic
def create_product(
    *,
    actor,
    name,
    price,
    unit="each",
    description="",
    sku=None,
    barcodes=(),
    cost_price=None,
    track_stock=True,
    category=None,
):
    subscriptions.check_limit("limits.products", Product.objects.filter(is_active=True).count())
    currency = _currency()
    price = validate_money(price, currency, field="Price")
    if cost_price is not None:
        cost_price = validate_money(cost_price, currency, field="Cost price")
    sku = sku or None
    _ensure_unique_sku(sku)

    product = Product.objects.create(
        name=name,
        description=description,
        unit=unit,
        track_stock=track_stock,
        category=_resolve_category(category),
    )
    variant = Variant.objects.create(product=product, sku=sku, cost_price=cost_price)
    set_barcodes(variant, barcodes)
    _new_price(variant, price, currency, actor)
    audit.record(
        action="product.created",
        target_type="product",
        target_id=product.id,
        actor=actor,
        after={**_product_snapshot(product, variant), "price": format_money(price, currency)},
    )
    return product


def _new_price(variant, amount, currency, actor):
    version = PriceVersion.objects.create(
        variant=variant,
        amount=amount,
        currency=currency,
        effective_from=timezone.now(),
        created_by_membership_id=getattr(actor, "pk", None),
    )
    variant.current_price = version
    variant.save(update_fields=["current_price", "updated_at"])
    return version


@transaction.atomic
def update_product(
    product, *, actor, sku=..., barcodes=..., cost_price=..., category=..., **changes
):
    """Update product fields and its default variant. `...` means "not provided"."""
    if category is not ...:
        if category and str(category) == str(product.category_id):
            changes["category_id"] = product.category_id  # unchanged, even if now archived
        else:
            resolved = _resolve_category(category)
            changes["category_id"] = resolved.id if resolved else None
    variant = default_variant(product)
    before = _product_snapshot(product, variant)
    unknown = set(changes) - set(PRODUCT_FIELDS)
    if unknown:
        raise DomainError(f"Unknown fields: {sorted(unknown)}", code="validation_error")
    if changes.get("is_active") and not product.is_active:
        subscriptions.check_limit("limits.products", Product.objects.filter(is_active=True).count())
    for field, value in changes.items():
        setattr(product, field, value)
    product.save()

    variant_changed = False
    if sku is not ...:
        sku = sku or None
        _ensure_unique_sku(sku, exclude_variant_id=variant.id)
        variant.sku = sku
        variant_changed = True
    if cost_price is not ...:
        variant.cost_price = (
            None
            if cost_price is None
            else validate_money(cost_price, _currency(), field="Cost price")
        )
        variant_changed = True
    if variant_changed:
        variant.save()
    if barcodes is not ...:
        set_barcodes(variant, barcodes)

    after = _product_snapshot(product, variant)
    if after != before:
        audit.record(
            action="product.updated",
            target_type="product",
            target_id=product.id,
            actor=actor,
            before=before,
            after=after,
        )
    return product


@transaction.atomic
def change_price(product, *, actor, amount, reason=""):
    """New price version for the product's default variant. Approval workflows (Phase 4/6)
    will gate this; for now catalogue.product.edit is required."""
    variant = default_variant(product)
    currency = _currency()
    amount = validate_money(amount, currency, field="Price")
    old = variant.current_price
    if old is not None and old.amount == amount:
        return old
    version = _new_price(variant, amount, currency, actor)
    audit.record(
        action="price.changed",
        target_type="product",
        target_id=product.id,
        actor=actor,
        before={
            "price": format_money(old.amount, currency) if old else None,
            "price_version_id": str(old.id) if old else None,
        },
        after={"price": format_money(amount, currency), "price_version_id": str(version.id)},
        reason=reason,
    )
    return version
