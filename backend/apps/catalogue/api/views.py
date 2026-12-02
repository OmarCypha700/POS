from django.db.models import Prefetch, Q
from drf_spectacular.utils import OpenApiParameter, extend_schema
from rest_framework import mixins, serializers, status, viewsets
from rest_framework.decorators import action
from rest_framework.exceptions import PermissionDenied
from rest_framework.response import Response

from apps.platform_core.policy import check, get_actor

from .. import services
from ..models import Barcode, Category, PriceVersion, Product, Variant

MONEY = {"max_digits": 18, "decimal_places": 4}


def can_see_cost(request):
    return check(get_actor(request), "catalogue.cost.view")


class ProductSerializer(serializers.ModelSerializer):
    """A product with its default variant's fields flattened in."""

    variant_id = serializers.SerializerMethodField()
    sku = serializers.SerializerMethodField()
    barcodes = serializers.SerializerMethodField()
    price = serializers.SerializerMethodField()
    price_version_id = serializers.SerializerMethodField()
    currency = serializers.SerializerMethodField()
    cost_price = serializers.SerializerMethodField()

    class Meta:
        model = Product
        fields = [
            "id",
            "name",
            "description",
            "unit",
            "track_stock",
            "is_active",
            "category",
            "variant_id",
            "sku",
            "barcodes",
            "price",
            "price_version_id",
            "currency",
            "cost_price",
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


class ProductWriteSerializer(serializers.Serializer):
    name = serializers.CharField(max_length=200)
    description = serializers.CharField(required=False, allow_blank=True)
    unit = serializers.CharField(max_length=20, required=False)
    track_stock = serializers.BooleanField(required=False)
    is_active = serializers.BooleanField(required=False)
    category = serializers.UUIDField(required=False, allow_null=True)
    sku = serializers.CharField(max_length=64, required=False, allow_null=True, allow_blank=True)
    barcodes = serializers.ListField(
        child=serializers.CharField(max_length=64), required=False, max_length=20
    )
    cost_price = serializers.DecimalField(required=False, allow_null=True, **MONEY)
    price = serializers.DecimalField(required=True, **MONEY)


class PriceVersionSerializer(serializers.ModelSerializer):
    class Meta:
        model = PriceVersion
        fields = ["id", "amount", "currency", "effective_from", "created_by_membership_id"]
        read_only_fields = fields


class PriceChangeSerializer(serializers.Serializer):
    amount = serializers.DecimalField(**MONEY)
    reason = serializers.CharField(required=False, allow_blank=True, max_length=300)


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

    @extend_schema(request=ProductWriteSerializer, responses={201: ProductSerializer})
    def create(self, request):
        data = ProductWriteSerializer(data=request.data)
        data.is_valid(raise_exception=True)
        self._require_cost_permission(data.validated_data)
        product = services.create_product(actor=get_actor(request), **data.validated_data)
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
