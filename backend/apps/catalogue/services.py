"""Catalogue commands. Each change is audited in the same transaction; product count is a
plan limit (limits.products)."""

import re
import unicodedata

from django.db import transaction
from django.db.models import Q
from django.utils import timezone

from apps.audit import services as audit
from apps.organisations import services as orgs
from apps.platform_core.errors import ConflictError, DomainError
from apps.platform_core.money import format_money, validate_money
from apps.subscriptions import services as subscriptions

from . import barcodes as barcode_rules
from .models import Barcode, Category, PriceVersion, Product, Variant

PRODUCT_FIELDS = [
    "name",
    "description",
    "unit",
    "track_stock",
    "track_batches",
    "is_active",
    "category_id",
]
CATEGORY_FIELDS = ["name", "sort_order", "is_active"]
MAX_CATEGORIES = 100  # one level, shown as buttons on the till (doc 13 D10)

# Why a product's stock cannot stop being counted now. Apps above this one register their
# reason (doc 27 §5.7): each is called with the product and returns a sentence or None.
_uncount_blockers = []


def register_uncount_blocker(provider):
    if provider not in _uncount_blockers:
        _uncount_blockers.append(provider)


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


def _sku_words(text, count, length):
    plain = unicodedata.normalize("NFKD", str(text or "")).encode("ascii", "ignore").decode()
    return [word[:length] for word in re.findall(r"[A-Z0-9]+", plain.upper())[:count]]


def generate_sku(name, variant_name="", reserved=()):
    """A readable SKU made from the names, for when none was typed: "Don Simon" + "Delight"
    gives DON-SIMO-DELIGH, then DON-SIMO-DELIGH-2 if that is taken. `reserved` are SKUs about
    to be used by other items being saved at the same time."""
    base = "-".join(_sku_words(name, 3, 4) + _sku_words(variant_name, 2, 6)) or "ITEM"
    taken = {str(sku).upper() for sku in reserved if sku}
    sku, number = base, 1
    while sku in taken or Variant.objects.filter(sku__iexact=sku).exists():
        number += 1
        sku = f"{base}-{number}"
    return sku


def set_barcodes(variant, codes):
    """Make `codes` the variant's active barcodes. Codes are reused, never deleted.

    Step 7.1: a newly entered code shaped like a supplier barcode (8, 12 or 13 digits) must
    have the right check digit. Codes the variant already has are left as they are."""
    codes = [c.strip() for c in codes if c and c.strip()]
    if len(set(codes)) != len(codes):
        raise DomainError("The same barcode is listed twice.", code="duplicate_barcode")
    kept = set(
        Barcode.objects.filter(variant=variant, is_active=True).values_list("code", flat=True)
    )
    for code in codes:
        problem = None if code in kept else barcode_rules.problem_with(code)
        if problem:
            raise DomainError(problem, code="invalid_barcode", extra={"barcode": code})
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
    track_batches=False,
    category=None,
    variant_name="",  # only shapes a generated SKU; add_variant names the variant
    reserved_skus=(),
):
    subscriptions.check_limit("limits.products", Product.objects.filter(is_active=True).count())
    currency = _currency()
    price = validate_money(price, currency, field="Price")
    if cost_price is not None:
        cost_price = validate_money(cost_price, currency, field="Cost price")
    if track_batches and not track_stock:
        raise DomainError("Batches need stock to be counted.", code="batches_need_stock")
    sku = sku or generate_sku(name, variant_name, reserved_skus)
    _ensure_unique_sku(sku)

    product = Product.objects.create(
        name=name,
        description=description,
        unit=unit,
        track_stock=track_stock,
        track_batches=track_batches,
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


@transaction.atomic
def create_product_with_variants(*, actor, variant_name, more_variants, **fields):
    """A new product sold in several variants, saved all together or not at all. `fields` and
    `variant_name` describe the first variant, `more_variants` the others."""
    typed = [fields.get("sku"), *(values.get("sku") for values in more_variants)]
    product = create_product(
        actor=actor,
        variant_name=variant_name if more_variants else "",
        reserved_skus=typed,
        **fields,
    )
    if more_variants:  # keep the order they were typed in
        first = default_variant(product)
        first.sort_order = 1
        first.save()
    for values in more_variants:
        add_variant(product, actor=actor, default_name=variant_name, reserved_skus=typed, **values)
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
    if changes.get("track_stock") is False and product.track_stock:
        reasons = [reason for provider in _uncount_blockers if (reason := provider(product))]
        if reasons:
            raise ConflictError(" ".join(reasons), code="product_on_order")
    if changes.get("is_active") and not product.is_active:
        subscriptions.check_limit("limits.products", Product.objects.filter(is_active=True).count())
    for field, value in changes.items():
        setattr(product, field, value)
    if not product.track_stock:
        if changes.get("track_batches"):
            raise DomainError("Batches need stock to be counted.", code="batches_need_stock")
        product.track_batches = False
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


def record_received_cost(variant, *, unit_cost, actor, source_type, source_id):
    """Goods arrived at this cost (step 4.7, D11): the variant's cost price becomes the
    latest received cost. Each stock movement keeps its own unit cost, so an average cost
    can be worked out later. Audited only when the cost changes."""
    unit_cost = validate_money(unit_cost, _currency(), field="Unit cost")
    if variant.cost_price is not None and variant.cost_price == unit_cost:
        return variant
    before = format_money(variant.cost_price, _currency())
    variant.cost_price = unit_cost
    variant.save()
    audit.record(
        action="product.cost_updated",
        target_type="product",
        target_id=variant.product_id,
        actor=actor,
        before={"cost_price": before, "variant": str(variant.id)},
        after={
            "cost_price": format_money(unit_cost, _currency()),
            "variant": str(variant.id),
            "source": f"{source_type}:{source_id}",
        },
    )
    return variant


# ---------------------------------------------------------------- variants (step 4.8)

MAX_VARIANTS = 50  # sizes/options of one product


def _clean_variant_name(name):
    return " ".join(str(name or "").split())[:100]


def _ensure_unique_variant_name(product, name, exclude_id=None):
    qs = Variant.objects.filter(product=product, name__iexact=name)
    if exclude_id:
        qs = qs.exclude(pk=exclude_id)
    if qs.exists():
        raise ConflictError(
            f"{product.name} already has a variant called '{name}'.",
            code="duplicate_variant",
        )


def _variant_snapshot(variant):
    return {
        "variant": str(variant.id),
        "name": variant.name,
        "sku": variant.sku,
        "is_active": variant.is_active,
        "cost_price": format_money(variant.cost_price, _currency()),
        "barcodes": sorted(
            Barcode.objects.filter(variant=variant, is_active=True).values_list("code", flat=True)
        ),
    }


@transaction.atomic
def add_variant(
    product,
    *,
    actor,
    name,
    price,
    sku=None,
    barcodes=(),
    cost_price=None,
    default_name=None,
    reserved_skus=(),
):
    """Another size or option of a product, with its own price, SKU, barcodes, cost and stock
    (step 4.8). Variants count towards the products limit as one product (D15). Once a
    product has more than one variant every variant needs a name, so the till can tell them
    apart: `default_name` names the existing one when it has none yet."""
    if Variant.objects.filter(product=product).count() >= MAX_VARIANTS:
        raise DomainError(
            f"A product can have up to {MAX_VARIANTS} variants.", code="too_many_variants"
        )
    name = _clean_variant_name(name)
    if not name:
        raise DomainError("Name the variant, e.g. 500ml or Mango.", code="variant_name_required")
    default = default_variant(product)
    if not default.name:
        default_name = _clean_variant_name(default_name)
        if not default_name:
            raise DomainError(
                f"Name the variant of {product.name} sold now as well, e.g. 330ml.",
                code="variant_name_required",
                extra={"field": "default_name"},
            )
        if default_name.lower() == name.lower():
            raise ConflictError("The two variants need different names.", code="duplicate_variant")
        before = _variant_snapshot(default)
        default.name = default_name
        default.save()
        audit.record(
            action="variant.updated",
            target_type="product",
            target_id=product.id,
            actor=actor,
            before=before,
            after=_variant_snapshot(default),
        )
    _ensure_unique_variant_name(product, name)
    currency = _currency()
    price = validate_money(price, currency, field="Price")
    if cost_price is not None:
        cost_price = validate_money(cost_price, currency, field="Cost price")
    sku = sku or generate_sku(product.name, name, reserved_skus)
    _ensure_unique_sku(sku)
    # Last, once the variants have been put in an order.
    last = max(Variant.objects.filter(product=product).values_list("sort_order", flat=True))
    variant = Variant.objects.create(
        product=product,
        name=name,
        sku=sku,
        cost_price=cost_price,
        is_default=False,
        sort_order=last + 1 if last else 0,
    )
    set_barcodes(variant, barcodes)
    _new_price(variant, price, currency, actor)
    audit.record(
        action="variant.created",
        target_type="product",
        target_id=product.id,
        actor=actor,
        after={**_variant_snapshot(variant), "price": format_money(price, currency)},
    )
    return variant


@transaction.atomic
def reorder_variants(product, *, actor, variant_ids):
    """Put a product's variants in the order given, as the till then lists them."""
    variants = {v.id: v for v in Variant.objects.filter(product=product)}
    if len(variant_ids) != len(variants) or set(variant_ids) != set(variants):
        raise DomainError(
            f"The variants of {product.name} have changed. Reload and try again.",
            code="variants_changed",
        )
    before = [v.name for v in sorted(variants.values(), key=variant_order)]
    for position, variant_id in enumerate(variant_ids, start=1):
        variant = variants[variant_id]
        if variant.sort_order != position:
            variant.sort_order = position
            variant.save()  # never bulk_update: tills pull what has a new version
    audit.record(
        action="variant.reordered",
        target_type="product",
        target_id=product.id,
        actor=actor,
        before={"order": before},
        after={"order": [variants[i].name for i in variant_ids]},
    )


def variant_order(variant):
    return (variant.sort_order, not variant.is_default, variant.name.lower())


@transaction.atomic
def fill_missing_skus():
    """Give every variant of the current business that has no SKU one made from the names.
    Returns [(label, sku)]."""
    filled = []
    missing = Variant.objects.filter(Q(sku__isnull=True) | Q(sku="")).select_related("product")
    for variant in missing.order_by("product__name", "sort_order", "name"):
        alone = Variant.objects.filter(product=variant.product).count() == 1
        before = _variant_snapshot(variant)
        variant.sku = generate_sku(variant.product.name, "" if alone else variant.name)
        variant.save()
        audit.record(
            action="variant.updated",
            target_type="product",
            target_id=variant.product_id,
            before=before,
            after=_variant_snapshot(variant),
        )
        filled.append((str(variant), variant.sku))
    return filled


@transaction.atomic
def update_variant(
    variant, *, actor, name=..., sku=..., barcodes=..., cost_price=..., is_active=...
):
    """Edit one size or option. `...` means "not provided". The default variant stays for
    sale while the product is (archive the product instead); a name can only be removed
    when the product has a single variant."""
    product = variant.product
    before = _variant_snapshot(variant)
    if name is not ...:
        name = _clean_variant_name(name)
        if not name and Variant.objects.filter(product=product).exclude(pk=variant.pk).exists():
            raise DomainError("Each variant needs a name.", code="variant_name_required")
        if name:
            _ensure_unique_variant_name(product, name, exclude_id=variant.id)
        variant.name = name
    if sku is not ...:
        sku = sku or None
        _ensure_unique_sku(sku, exclude_variant_id=variant.id)
        variant.sku = sku
    if cost_price is not ...:
        variant.cost_price = (
            None
            if cost_price is None
            else validate_money(cost_price, _currency(), field="Cost price")
        )
    if is_active is not ...:
        if not is_active and variant.is_default:
            raise DomainError(
                f"The first size of {product.name} cannot be taken off sale on its own. "
                "Take the whole product off sale instead.",
                code="default_variant",
            )
        variant.is_active = bool(is_active)
    variant.save()
    if barcodes is not ...:
        set_barcodes(variant, barcodes)
    after = _variant_snapshot(variant)
    if after != before:
        audit.record(
            action="variant.updated",
            target_type="product",
            target_id=product.id,
            actor=actor,
            before=before,
            after=after,
        )
    return variant


@transaction.atomic
def change_variant_price(variant, *, actor, amount, reason="", approval_request_id=None, note=None):
    """New price version for one variant. Same rules as change_price. The pricing assistant
    (step 6.7) names its approval and adds `note` (the run) to the audit entry."""
    currency = _currency()
    amount = validate_money(amount, currency, field="Price")
    old = variant.current_price
    if old is not None and old.amount == amount:
        return old
    version = _new_price(variant, amount, currency, actor)
    audit.record(
        action="price.changed",
        target_type="product",
        target_id=variant.product_id,
        actor=actor,
        before={
            "variant": str(variant.id),
            "price": format_money(old.amount, currency) if old else None,
            "price_version_id": str(old.id) if old else None,
        },
        after={
            "variant": str(variant.id),
            "price": format_money(amount, currency),
            "price_version_id": str(version.id),
            **(note or {}),
        },
        reason=reason,
        approval_request_id=approval_request_id,
    )
    return version


# ---------------------------------------------------------------- in-store barcodes (7.1)

MAX_GIVE_BARCODES = 500


@transaction.atomic
def give_in_store_barcodes(variant_ids, *, actor):
    """Give each listed variant that has no barcode an in-store EAN-13 ("04…", doc 22 §5.4,
    ADR-053), numbered on from the business's highest in-store code. Variants that already
    have a barcode are skipped, never changed. Returns (given, skipped) lists."""
    ids = list(dict.fromkeys(str(i) for i in variant_ids))
    if not ids:
        raise DomainError("Choose at least one product.", code="validation_error")
    if len(ids) > MAX_GIVE_BARCODES:
        raise DomainError(
            f"Give barcodes to at most {MAX_GIVE_BARCODES} products at a time.",
            code="validation_error",
        )
    variants = {
        str(v.id): v
        for v in Variant.objects.select_related("product")
        .select_for_update()
        .filter(pk__in=ids, is_active=True, product__is_active=True)
    }
    unknown = [i for i in ids if i not in variants]
    if unknown:
        raise DomainError(
            "Some products are not part of this business or are not for sale.",
            code="unknown_variant",
            extra={"variants": unknown},
        )
    numbers = [
        barcode_rules.in_store_number(code)
        for code in Barcode.objects.filter(
            code__startswith=barcode_rules.IN_STORE_PREFIX
        ).values_list("code", flat=True)
    ]
    last = max((n for n in numbers if n is not None), default=0)
    has_code = set(
        Barcode.objects.filter(variant_id__in=ids, is_active=True).values_list(
            "variant_id", flat=True
        )
    )
    given, skipped = [], []
    for vid in ids:
        variant = variants[vid]
        if variant.id in has_code:
            skipped.append({"variant": vid, "reason": "already_has_barcode"})
            continue
        last += 1
        code = barcode_rules.in_store_code(last)
        Barcode.objects.create(variant=variant, code=code)
        given.append({"variant": vid, "name": str(variant), "code": code})
    if given:
        audit.record(
            action="product.barcodes_given",
            target_type="business",
            target_id="",
            actor=actor,
            after={"count": len(given), "first": given[0]["code"], "last": given[-1]["code"]},
        )
    return given, skipped
