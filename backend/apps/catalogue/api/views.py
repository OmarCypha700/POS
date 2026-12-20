import uuid

from django.db.models import Prefetch, Q
from drf_spectacular.types import OpenApiTypes
from drf_spectacular.utils import (
    OpenApiParameter,
    extend_schema,
    extend_schema_field,
    inline_serializer,
)
from rest_framework import mixins, serializers, status, viewsets
from rest_framework.decorators import action
from rest_framework.exceptions import NotFound, PermissionDenied
from rest_framework.response import Response

from apps.platform_core.policy import check, get_actor

from .. import services
from ..models import Barcode, Category, PriceVersion, Product, Variant

MONEY = {"max_digits": 18, "decimal_places": 4}


def _uuid_or_none(value):
    try:
        return uuid.UUID(str(value))
    except ValueError:
        return None


def can_see_cost(request):
    return check(get_actor(request), "catalogue.cost.view")


class VariantSerializer(serializers.ModelSerializer):
    """One variant (size, flavour) of a product (step 4.8)."""

    barcodes = serializers.SerializerMethodField()
    price = serializers.SerializerMethodField()
    price_version_id = serializers.SerializerMethodField()
    currency = serializers.SerializerMethodField()
    cost_price = serializers.SerializerMethodField()

    class Meta:
        model = Variant
        fields = [
            "id",
            "name",
            "sku",
            "is_default",
            "sort_order",
            "is_active",
            "barcodes",
            "price",
            "price_version_id",
            "currency",
            "cost_price",
            "server_version",
        ]
        read_only_fields = fields

    def get_barcodes(self, variant) -> list[str]:
        return sorted(b.code for b in variant.barcodes.all() if b.is_active)

    def get_price(self, variant) -> str | None:
        return str(variant.current_price.amount) if variant.current_price else None

    def get_price_version_id(self, variant) -> str | None:
        return str(variant.current_price.id) if variant.current_price else None

    def get_currency(self, variant) -> str | None:
        return variant.current_price.currency if variant.current_price else None

    def get_cost_price(self, variant) -> str | None:
        if not self.context.get("show_cost") or variant.cost_price is None:
            return None
        return str(variant.cost_price)


class ProductSerializer(serializers.ModelSerializer):
    """A product with its default variant's fields flattened in, and all its variants
    (default first, then by name)."""

    variant_id = serializers.SerializerMethodField()
    sku = serializers.SerializerMethodField()
    barcodes = serializers.SerializerMethodField()
    price = serializers.SerializerMethodField()
    price_version_id = serializers.SerializerMethodField()
    currency = serializers.SerializerMethodField()
    cost_price = serializers.SerializerMethodField()
    variants = serializers.SerializerMethodField()

    class Meta:
        model = Product
        fields = [
            "id",
            "name",
            "description",
            "unit",
            "track_stock",
            "track_batches",
            "is_active",
            "category",
            "variant_id",
            "sku",
            "barcodes",
            "price",
            "price_version_id",
            "currency",
            "cost_price",
            "variants",
            "server_version",
            "created_at",
            "updated_at",
        ]
        read_only_fields = fields

    def _variant(self, product):
        return next(v for v in product.variants.all() if v.is_default)

    def get_variant_id(self, product) -> str:
        return str(self._variant(product).id)

    def get_sku(self, product) -> str | None:
        return self._variant(product).sku

    def get_barcodes(self, product) -> list[str]:
        return sorted(b.code for b in self._variant(product).barcodes.all() if b.is_active)

    def get_price(self, product) -> str | None:
        price = self._variant(product).current_price
        return str(price.amount) if price else None

    def get_price_version_id(self, product) -> str | None:
        price = self._variant(product).current_price
        return str(price.id) if price else None

    def get_currency(self, product) -> str | None:
        price = self._variant(product).current_price
        return price.currency if price else None

    def get_cost_price(self, product) -> str | None:
        if not self.context.get("show_cost"):
            return None
        cost = self._variant(product).cost_price
        return str(cost) if cost is not None else None

    @extend_schema_field(VariantSerializer(many=True))
    def get_variants(self, product):
        rows = sorted(product.variants.all(), key=services.variant_order)
        return VariantSerializer(rows, many=True, context=self.context).data


class ProductWriteSerializer(serializers.Serializer):
    name = serializers.CharField(max_length=200)
    description = serializers.CharField(required=False, allow_blank=True)
    unit = serializers.CharField(max_length=20, required=False)
    track_stock = serializers.BooleanField(required=False)
    track_batches = serializers.BooleanField(required=False)
    is_active = serializers.BooleanField(required=False)
    category = serializers.UUIDField(required=False, allow_null=True)
    sku = serializers.CharField(max_length=64, required=False, allow_null=True, allow_blank=True)
    barcodes = serializers.ListField(
        child=serializers.CharField(max_length=64), required=False, max_length=20
    )
    cost_price = serializers.DecimalField(required=False, allow_null=True, **MONEY)
    price = serializers.DecimalField(required=True, **MONEY)


class VariantCreateSerializer(serializers.Serializer):
    name = serializers.CharField(max_length=100)
    default_name = serializers.CharField(max_length=100, required=False, allow_blank=True)
    sku = serializers.CharField(max_length=64, required=False, allow_null=True, allow_blank=True)
    barcodes = serializers.ListField(
        child=serializers.CharField(max_length=64), required=False, max_length=20
    )
    cost_price = serializers.DecimalField(required=False, allow_null=True, **MONEY)
    price = serializers.DecimalField(**MONEY)


class NewVariantSerializer(serializers.Serializer):
    name = serializers.CharField(max_length=100)
    sku = serializers.CharField(max_length=64, required=False, allow_null=True, allow_blank=True)
    barcodes = serializers.ListField(
        child=serializers.CharField(max_length=64), required=False, max_length=20
    )
    cost_price = serializers.DecimalField(required=False, allow_null=True, **MONEY)
    price = serializers.DecimalField(**MONEY)


class ProductCreateSerializer(ProductWriteSerializer):
    """A new product, optionally with variants: the product's own price, SKU, barcodes and cost
    are then the first variant's, named `variant_name`."""

    variant_name = serializers.CharField(max_length=100, required=False, allow_blank=True)
    more_variants = NewVariantSerializer(many=True, required=False, max_length=49)


class VariantOrderSerializer(serializers.Serializer):
    variants = serializers.ListField(child=serializers.UUIDField(), min_length=1, max_length=50)


class VariantUpdateSerializer(serializers.Serializer):
    name = serializers.CharField(max_length=100, required=False, allow_blank=True)
    sku = serializers.CharField(max_length=64, required=False, allow_null=True, allow_blank=True)
    barcodes = serializers.ListField(
        child=serializers.CharField(max_length=64), required=False, max_length=20
    )
    cost_price = serializers.DecimalField(required=False, allow_null=True, **MONEY)
    price = serializers.DecimalField(required=False, **MONEY)
    is_active = serializers.BooleanField(required=False)


class PriceVersionSerializer(serializers.ModelSerializer):
    class Meta:
        model = PriceVersion
        fields = ["id", "amount", "currency", "effective_from", "created_by_membership_id"]
        read_only_fields = fields


class PriceChangeSerializer(serializers.Serializer):
    amount = serializers.DecimalField(**MONEY)
    reason = serializers.CharField(required=False, allow_blank=True, max_length=300)


class GiveBarcodesSerializer(serializers.Serializer):
    variants = serializers.ListField(child=serializers.UUIDField(), min_length=1, max_length=500)


GIVEN_BARCODES = inline_serializer(
    "GivenBarcodes",
    {
        "given": inline_serializer(
            "GivenBarcode",
            {
                "variant": serializers.UUIDField(),
                "name": serializers.CharField(),
                "code": serializers.CharField(),
            },
            many=True,
        ),
        "skipped": inline_serializer(
            "SkippedBarcode",
            {"variant": serializers.UUIDField(), "reason": serializers.CharField()},
            many=True,
        ),
    },
)


class ProductViewSet(mixins.ListModelMixin, mixins.RetrieveModelMixin, viewsets.GenericViewSet):
    serializer_class = ProductSerializer
    isolation_model = Product
    pagination_ordering = "name"
    http_method_names = ["get", "post", "patch", "head", "options"]
    required_permissions = {
        "list": "catalogue.product.view",
        "retrieve": "catalogue.product.view",
        "create": "catalogue.product.create",
        "partial_update": "catalogue.product.edit",
        "prices": "catalogue.product.view",
        "price": "catalogue.product.edit",
        "variants": "catalogue.product.edit",
        "variant": "catalogue.product.edit",
        "variant_order": "catalogue.product.edit",
        "give_barcodes": "catalogue.product.edit",
    }

    def get_queryset(self):
        if getattr(self, "swagger_fake_view", False):
            return Product.all_tenants.none()
        variants = Variant.objects.select_related("current_price").prefetch_related(
            Prefetch("barcodes", queryset=Barcode.objects.all())
        )
        qs = Product.objects.prefetch_related(Prefetch("variants", queryset=variants))
        params = self.request.query_params
        if params.get("active") in ("true", "false"):
            qs = qs.filter(is_active=params["active"] == "true")
        if params.get("category") == "none":
            qs = qs.filter(category__isnull=True)
        elif params.get("category"):
            qs = qs.filter(category_id=params["category"])
        if params.get("search"):
            term = params["search"].strip()
            qs = qs.filter(
                Q(name__icontains=term)
                | Q(variants__name__icontains=term, variants__is_active=True)
                | Q(variants__sku__iexact=term)
                | Q(variants__barcodes__code=term, variants__barcodes__is_active=True)
            ).distinct()
        return qs

    def get_serializer_context(self):
        return {**super().get_serializer_context(), "show_cost": can_see_cost(self.request)}

    def _require_cost_permission(self, data):
        if data.get("cost_price") is not None and not can_see_cost(self.request):
            raise PermissionDenied("You cannot set cost prices.")

    def _respond(self, product, code=status.HTTP_200_OK):
        product = self.get_queryset().get(pk=product.pk)
        return Response(self.get_serializer(product).data, status=code)

    @extend_schema(
        parameters=[
            OpenApiParameter("search", str, description="Name contains, or exact SKU / barcode"),
            OpenApiParameter("active", bool),
            OpenApiParameter("category", str, description="Category id, or 'none'"),
        ]
    )
    def list(self, request, *args, **kwargs):
        return super().list(request, *args, **kwargs)

    @extend_schema(request=ProductCreateSerializer, responses={201: ProductSerializer})
    def create(self, request):
        data = ProductCreateSerializer(data=request.data)
        data.is_valid(raise_exception=True)
        values = dict(data.validated_data)
        variant_name = values.pop("variant_name", None)
        more = values.pop("more_variants", [])
        for row in [values, *more]:
            self._require_cost_permission(row)
        actor = get_actor(request)
        # Adding variants needs the same permission here as on an existing product.
        if more and not check(actor, "catalogue.product.edit"):
            raise PermissionDenied("You cannot add variants.")
        product = services.create_product_with_variants(
            actor=actor, variant_name=variant_name, more_variants=more, **values
        )
        return self._respond(product, status.HTTP_201_CREATED)

    @extend_schema(request=ProductWriteSerializer, responses=ProductSerializer)
    def partial_update(self, request, pk=None):
        product = self.get_object()
        data = ProductWriteSerializer(data=request.data, partial=True)
        data.is_valid(raise_exception=True)
        values = dict(data.validated_data)
        if "cost_price" in values:
            self._require_cost_permission({"cost_price": 0})
        price = values.pop("price", None)
        services.update_product(product, actor=get_actor(request), **values)
        if price is not None:
            services.change_price(product, actor=get_actor(request), amount=price)
        return self._respond(product)

    @extend_schema(responses=PriceVersionSerializer(many=True))
    @action(detail=True, methods=["get"])
    def prices(self, request, pk=None):
        product = self.get_object()
        versions = PriceVersion.objects.filter(variant__product=product).order_by("-effective_from")
        return Response(PriceVersionSerializer(versions, many=True).data)

    @extend_schema(request=PriceChangeSerializer, responses=ProductSerializer)
    @action(detail=True, methods=["post"])
    def price(self, request, pk=None):
        product = self.get_object()
        data = PriceChangeSerializer(data=request.data)
        data.is_valid(raise_exception=True)
        services.change_price(product, actor=get_actor(request), **data.validated_data)
        return self._respond(product)

    @extend_schema(request=VariantCreateSerializer, responses={201: ProductSerializer})
    @action(detail=True, methods=["post"])
    def variants(self, request, pk=None):
        """Add a variant (step 4.8)."""
        product = self.get_object()
        data = VariantCreateSerializer(data=request.data)
        data.is_valid(raise_exception=True)
        self._require_cost_permission(data.validated_data)
        services.add_variant(product, actor=get_actor(request), **data.validated_data)
        return self._respond(product, status.HTTP_201_CREATED)

    @extend_schema(
        request=VariantUpdateSerializer,
        responses=ProductSerializer,
        parameters=[OpenApiParameter("variant_id", OpenApiTypes.UUID, OpenApiParameter.PATH)],
    )
    @action(detail=True, methods=["patch"], url_path=r"variants/(?P<variant_id>[^/.]+)")
    def variant(self, request, pk=None, variant_id=None):
        """Edit one variant: name, SKU, barcodes, cost, price, for sale."""
        product = self.get_object()
        variant = Variant.objects.filter(product=product, pk=_uuid_or_none(variant_id)).first()
        if variant is None:
            raise NotFound("No such variant.")
        data = VariantUpdateSerializer(data=request.data, partial=True)
        data.is_valid(raise_exception=True)
        values = dict(data.validated_data)
        if "cost_price" in values:
            self._require_cost_permission({"cost_price": 0})
        price = values.pop("price", None)
        actor = get_actor(request)
        services.update_variant(variant, actor=actor, **values)
        if price is not None:
            services.change_variant_price(variant, actor=actor, amount=price)
        return self._respond(product)

    @extend_schema(request=VariantOrderSerializer, responses=ProductSerializer)
    @action(detail=True, methods=["post"], url_path="variant-order")
    def variant_order(self, request, pk=None):
        """The order the variants are listed in, here and on the till."""
        product = self.get_object()
        data = VariantOrderSerializer(data=request.data)
        data.is_valid(raise_exception=True)
        services.reorder_variants(
            product, actor=get_actor(request), variant_ids=data.validated_data["variants"]
        )
        return self._respond(product)

    @extend_schema(request=GiveBarcodesSerializer, responses=GIVEN_BARCODES)
    @action(detail=False, methods=["post"], url_path="give-barcodes")
    def give_barcodes(self, request):
        """Give products without a barcode an in-store one ("04…", step 7.1, ADR-053). It only
        works inside this business's own shops. Products that have a barcode are skipped."""
        data = GiveBarcodesSerializer(data=request.data)
        data.is_valid(raise_exception=True)
        given, skipped = services.give_in_store_barcodes(
            data.validated_data["variants"], actor=get_actor(request)
        )
        return Response({"given": given, "skipped": skipped})


class CategorySerializer(serializers.ModelSerializer):
    class Meta:
        model = Category
        fields = ["id", "name", "sort_order", "is_active", "server_version"]
        read_only_fields = ["id", "server_version"]
        extra_kwargs = {"sort_order": {"required": False}, "is_active": {"required": False}}
        # Name uniqueness is checked case-insensitively by the service.
        validators = []


class CategoryViewSet(
    mixins.ListModelMixin,
    mixins.RetrieveModelMixin,
    mixins.CreateModelMixin,
    mixins.UpdateModelMixin,
    viewsets.GenericViewSet,
):
    """Product categories (one level, step 3.2). Archive with is_active=false; never deleted."""

    serializer_class = CategorySerializer
    isolation_model = Category
    pagination_ordering = "sort_order"
    http_method_names = ["get", "post", "patch", "head", "options"]
    required_permissions = {
        "list": "catalogue.product.view",
        "retrieve": "catalogue.product.view",
        "create": "catalogue.product.edit",
        "partial_update": "catalogue.product.edit",
    }

    def get_queryset(self):
        if getattr(self, "swagger_fake_view", False):
            return Category.all_tenants.none()
        qs = Category.objects.all()
        if self.request.query_params.get("active") in ("true", "false"):
            qs = qs.filter(is_active=self.request.query_params["active"] == "true")
        return qs

    @extend_schema(parameters=[OpenApiParameter("active", bool)])
    def list(self, request, *args, **kwargs):
        return super().list(request, *args, **kwargs)

    def create(self, request):
        data = CategorySerializer(data=request.data)
        data.is_valid(raise_exception=True)
        category = services.create_category(actor=get_actor(request), **data.validated_data)
        return Response(CategorySerializer(category).data, status=status.HTTP_201_CREATED)

    def partial_update(self, request, pk=None):
        category = self.get_object()
        data = CategorySerializer(category, data=request.data, partial=True)
        data.is_valid(raise_exception=True)
        services.update_category(category, actor=get_actor(request), **data.validated_data)
        return Response(CategorySerializer(category).data)
