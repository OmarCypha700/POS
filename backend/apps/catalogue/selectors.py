"""Tenant-scoped catalogue reads for other modules (inventory, sales, sync)."""

from .models import PriceVersion, Product, Variant


def get_variant(variant_id):
    return Variant.objects.select_related("product", "current_price").filter(pk=variant_id).first()


def get_price_version(price_version_id):
    return PriceVersion.objects.filter(pk=price_version_id).first()


MAX_PRICING_VARIANTS = 2000


def variants_for_pricing(*, product_ids=(), category_ids=(), all_products=False, excluded=()):
    """Active variants of active products for the pricing assistant (step 6.7): the products
    named, those in the categories named, or all; never the excluded ones. With their cost
    and current price."""
    from django.db.models import Q

    qs = Variant.objects.filter(is_active=True, product__is_active=True)
    if not all_products:
        qs = qs.filter(
            Q(product_id__in=list(product_ids)) | Q(product__category_id__in=list(category_ids))
        )
    qs = qs.exclude(product_id__in=list(excluded)).select_related("product", "current_price")
    return [
        {
            "variant": v,
            "variant_id": v.id,
            "product_id": v.product_id,
            "name": f"{v.product.name} {v.name}".strip(),
            "cost": v.cost_price,
            "price": v.current_price.amount if v.current_price else None,
            "price_version_id": v.current_price_id,
        }
        for v in qs.order_by("product__name", "name")[: MAX_PRICING_VARIANTS + 1]
    ]


def active_products():
    return Product.objects.filter(is_active=True)


def active_product_count():
    """Counted the same way as the products limit (catalogue.services)."""
    return active_products().count()


def variant_names(ids):
    """{variant id: "Fanta 500ml"} (the product's name, then the variant's own if any)."""
    rows = Variant.objects.filter(pk__in=ids).values_list("id", "product__name", "name")
    return {i: f"{product} {name}".strip() for i, product, name in rows}


def audit_names():
    """Name lookups for the audit log (step 5.3)."""
    from .models import Category

    return {
        "variant": variant_names,
        "product": lambda ids: dict(Product.objects.filter(pk__in=ids).values_list("id", "name")),
        "category": lambda ids: dict(Category.objects.filter(pk__in=ids).values_list("id", "name")),
    }
