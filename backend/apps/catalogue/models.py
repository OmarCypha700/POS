"""Products, variants, price versions and barcodes (doc 05 §3.5, doc 11 §4.1).

Products are business-wide (one catalogue per business); stock is per branch (inventory).
Every product has one default variant now, so sizes/colours can be added later without
moving sale lines or stock off products.
"""

from django.db import models
from django.db.models import Q
from django.db.models.functions import Lower

from apps.platform_core.models import (
    AppendOnlyModel,
    AppendOnlyQuerySet,
    AppendOnlyTenantManager,
    MoneyField,
    TenantOwnedModel,
    VersionedModel,
)


class Category(VersionedModel, TenantOwnedModel):
    """One level of product grouping for the till (step 3.2, doc 13 D10). Archived rather than
    deleted, so tills learn about it through pull and old products keep their link."""

    name = models.CharField(max_length=60)
    sort_order = models.PositiveIntegerField(default=0)
    is_active = models.BooleanField(default=True)

    class Meta:
        constraints = [
            models.UniqueConstraint("tenant", Lower("name"), name="category_unique_name")
        ]
        verbose_name_plural = "categories"

    def __str__(self):
        return self.name


class Product(VersionedModel, TenantOwnedModel):
    name = models.CharField(max_length=200)
    category = models.ForeignKey(
        Category, on_delete=models.PROTECT, null=True, blank=True, related_name="products"
    )
    description = models.TextField(blank=True)
    unit = models.CharField(max_length=20, default="each")  # each, kg, litre, pack...
    track_stock = models.BooleanField(default=True)
    track_batches = models.BooleanField(default=False)  # doc 30; needs track_stock
    is_active = models.BooleanField(default=True)

    class Meta:
        indexes = [models.Index(fields=["tenant", "name"])]

    def __str__(self):
        return self.name


class Variant(VersionedModel, TenantOwnedModel):
    product = models.ForeignKey(Product, on_delete=models.PROTECT, related_name="variants")
    name = models.CharField(max_length=100, blank=True)  # blank for the default variant
    # NULL (not "") when absent, so the per-tenant unique constraint ignores products
    # without a SKU.
    sku = models.CharField(max_length=64, null=True, blank=True)  # noqa: DJ001
    is_default = models.BooleanField(default=True)
    is_active = models.BooleanField(default=True)
    # Where it comes among the product's variants; 0 until someone orders them.
    sort_order = models.PositiveIntegerField(default=0)
    cost_price = MoneyField(null=True, blank=True)  # hidden without catalogue.cost.view
    current_price = models.ForeignKey(
        "PriceVersion", on_delete=models.PROTECT, null=True, blank=True, related_name="+"
    )

    class Meta:
        constraints = [
            models.UniqueConstraint(
                fields=["tenant", "sku"], condition=Q(sku__isnull=False), name="variant_unique_sku"
            )
        ]

    def __str__(self):
        return f"{self.product.name} {self.name}".strip()


class PriceVersion(AppendOnlyModel, VersionedModel, TenantOwnedModel):
    """Immutable: a price change creates a new version. Sale lines keep the version used."""

    variant = models.ForeignKey(Variant, on_delete=models.PROTECT, related_name="price_versions")
    amount = MoneyField()
    currency = models.CharField(max_length=3)
    effective_from = models.DateTimeField()
    created_by_membership_id = models.UUIDField(null=True, blank=True)

    objects = AppendOnlyTenantManager()
    all_tenants = models.Manager.from_queryset(AppendOnlyQuerySet)()

    class Meta:
        base_manager_name = "all_tenants"
        indexes = [models.Index(fields=["variant", "effective_from"])]


class Barcode(VersionedModel, TenantOwnedModel):
    """Deactivated rather than deleted, so devices learn about removals through pull."""

    variant = models.ForeignKey(Variant, on_delete=models.PROTECT, related_name="barcodes")
    code = models.CharField(max_length=64)
    is_active = models.BooleanField(default=True)

    class Meta:
        constraints = [
            models.UniqueConstraint(fields=["tenant", "code"], name="barcode_unique_code")
        ]

    def __str__(self):
        return self.code
