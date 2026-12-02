"""Tenant-scoped catalogue reads for other modules (inventory, sales, sync)."""

from .models import PriceVersion, Product, Variant


def get_variant(variant_id):
    return Variant.objects.select_related("product", "current_price").filter(pk=variant_id).first()


def get_price_version(price_version_id):
    return PriceVersion.objects.filter(pk=price_version_id).first()


def active_products():
    return Product.objects.filter(is_active=True)


def active_product_count():
    """Counted the same way as the products limit (catalogue.services)."""
    return active_products().count()
