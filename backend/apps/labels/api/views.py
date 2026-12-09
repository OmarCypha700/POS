from django.http import HttpResponse
from drf_spectacular.types import OpenApiTypes
from drf_spectacular.utils import (
    OpenApiParameter,
    OpenApiResponse,
    extend_schema,
    extend_schema_field,
    inline_serializer,
)
from rest_framework import mixins, serializers, status, viewsets
from rest_framework.decorators import action
from rest_framework.response import Response
from rest_framework.views import APIView

from apps.platform_core.policy import get_actor, scope_branch_ids

from .. import services
from ..models import LabelPrintJob, LabelTemplate

PDF = {(200, "application/pdf"): OpenApiResponse(response=OpenApiTypes.BINARY)}


def _pdf(content, name, *, download):
    response = HttpResponse(content, content_type="application/pdf")
    kind = "attachment" if download else "inline"
    response["Content-Disposition"] = f'{kind}; filename="{name}"'
    response["Cache-Control"] = "no-store"
    return response


# ---------------------------------------------------------------- templates


class LabelTemplateSerializer(serializers.ModelSerializer):
    version = serializers.SerializerMethodField()
    layout = serializers.SerializerMethodField()

    class Meta:
        model = LabelTemplate
        fields = [
            "id",
            "name",
            "kind",
            "is_active",
            "starter_code",
            "version",
            "layout",
            "created_at",
            "updated_at",
        ]
        read_only_fields = fields

    def get_version(self, obj) -> int:
        return obj.current_version.number

    def get_layout(self, obj) -> dict:
        return obj.current_version.layout


class CreateTemplateSerializer(serializers.Serializer):
    name = serializers.CharField(max_length=80)
    layout = serializers.JSONField(required=False)
    copy_from = serializers.UUIDField(required=False)


class UpdateTemplateSerializer(serializers.Serializer):
    name = serializers.CharField(max_length=80, required=False)
    layout = serializers.JSONField(required=False)
    is_active = serializers.BooleanField(required=False)


class LabelTemplateViewSet(
    mixins.ListModelMixin, mixins.RetrieveModelMixin, viewsets.GenericViewSet
):
    """Label templates (step 7.1, doc 22 §5.2). Every business starts with five; changing a
    layout makes a new version, and old print jobs keep theirs. Archive with is_active=false."""

    serializer_class = LabelTemplateSerializer
    isolation_model = LabelTemplate
    pagination_ordering = "name"
    http_method_names = ["get", "post", "patch", "head", "options"]
    required_permissions = {
        "list": services.PRINT,
        "retrieve": services.PRINT,
        "create": services.MANAGE,
        "partial_update": services.MANAGE,
        "test_page": services.PRINT,
    }

    def get_queryset(self):
        if getattr(self, "swagger_fake_view", False):
            return LabelTemplate.all_tenants.none()
        qs = LabelTemplate.objects.select_related("current_version")
        if self.action == "list" and self.request.query_params.get("active") in ("true", "false"):
            qs = qs.filter(is_active=self.request.query_params["active"] == "true")
        return qs

    @extend_schema(parameters=[OpenApiParameter("active", bool)])
    def list(self, request, *args, **kwargs):
        services.ensure_starters()
        return super().list(request, *args, **kwargs)

    @extend_schema(request=CreateTemplateSerializer, responses={201: LabelTemplateSerializer})
    def create(self, request):
        data = CreateTemplateSerializer(data=request.data)
        data.is_valid(raise_exception=True)
        template = services.create_template(actor=get_actor(request), **data.validated_data)
        return Response(LabelTemplateSerializer(template).data, status=status.HTTP_201_CREATED)

    @extend_schema(request=UpdateTemplateSerializer, responses=LabelTemplateSerializer)
    def partial_update(self, request, pk=None):
        self.get_object()
        data = UpdateTemplateSerializer(data=request.data)
        data.is_valid(raise_exception=True)
        template = services.update_template(pk, actor=get_actor(request), **data.validated_data)
        return Response(LabelTemplateSerializer(template).data)

    @extend_schema(responses=PDF)
    @action(detail=True, methods=["get"], url_path="test-page")
    def test_page(self, request, pk=None):
        """The label printer's test page at this template's size (step 7.5): one label per
        barcode type, the business name and the date. Types that don't fit are left out and
        named in the X-Left-Out header. Nothing is recorded."""
        self.get_object()
        content, left_out = services.test_page(template=pk)
        response = _pdf(content, "label-test-page.pdf", download=False)
        response["X-Left-Out"] = ", ".join(left_out)
        return response


# ---------------------------------------------------------------- printing


class PrintLineSerializer(serializers.Serializer):
    variant = serializers.UUIDField()
    copies = serializers.IntegerField(min_value=1, max_value=services.MAX_COPIES, default=1)


class PrintRequestSerializer(serializers.Serializer):
    template = serializers.UUIDField()
    branch = serializers.UUIDField()
    start_position = serializers.IntegerField(min_value=1, default=1)
    lines = PrintLineSerializer(many=True, allow_empty=False)


class PrintJobSerializer(serializers.ModelSerializer):
    template = serializers.SerializerMethodField()
    template_name = serializers.SerializerMethodField()
    template_version = serializers.SerializerMethodField()
    printed_by_name = serializers.SerializerMethodField()

    class Meta:
        model = LabelPrintJob
        fields = [
            "id",
            "number",
            "branch",
            "template",
            "template_name",
            "template_version",
            "start_position",
            "label_count",
            "printed_by",
            "printed_by_name",
            "created_at",
        ]
        read_only_fields = fields

    def get_template(self, obj) -> str:
        return str(obj.template_version.template_id)

    def get_template_name(self, obj) -> str:
        return obj.template_version.template.name

    def get_template_version(self, obj) -> int:
        return obj.template_version.number

    def get_printed_by_name(self, obj) -> str:
        return obj.printed_by.user.display_name


class PrintLineOutSerializer(serializers.Serializer):
    variant = serializers.UUIDField(source="variant_id")
    copies = serializers.IntegerField()
    product_name = serializers.CharField()
    variant_name = serializers.CharField()
    price = serializers.DecimalField(max_digits=18, decimal_places=4, allow_null=True)
    price_version = serializers.UUIDField(source="price_version_id", allow_null=True)
    barcode = serializers.CharField()
    barcode_type = serializers.CharField()


class PrintJobDetailSerializer(PrintJobSerializer):
    lines = serializers.SerializerMethodField()

    class Meta(PrintJobSerializer.Meta):
        fields = [*PrintJobSerializer.Meta.fields, "lines"]
        read_only_fields = fields

    @extend_schema_field(PrintLineOutSerializer(many=True))
    def get_lines(self, obj):
        return PrintLineOutSerializer(obj.lines.order_by("position"), many=True).data


class LabelPrintJobViewSet(
    mixins.ListModelMixin, mixins.RetrieveModelMixin, viewsets.GenericViewSet
):
    """Label print jobs (step 7.1, doc 22 §5.2). POST `preview` gives the PDF without
    recording anything; POST records a job; `pdf` gives a job's PDF again, exactly as
    printed. Nothing is printed when a product does not fit: `label_does_not_fit` lists them."""

    serializer_class = PrintJobSerializer
    isolation_model = LabelPrintJob
    pagination_ordering = "-number"
    http_method_names = ["get", "post", "head", "options"]
    required_permissions = {
        "list": services.PRINT,
        "retrieve": services.PRINT,
        "create": services.PRINT,
        "preview": services.PRINT,
        "pdf": services.PRINT,
    }

    def get_queryset(self):
        if getattr(self, "swagger_fake_view", False):
            return LabelPrintJob.all_tenants.none()
        qs = LabelPrintJob.objects.select_related("template_version__template", "printed_by__user")
        branches = scope_branch_ids(get_actor(self.request), services.PRINT)
        if branches is not None:
            qs = qs.filter(branch_id__in=branches)
        return qs

    def retrieve(self, request, pk=None):
        return Response(PrintJobDetailSerializer(self.get_object()).data)

    @extend_schema(request=PrintRequestSerializer, responses={201: PrintJobSerializer})
    def create(self, request):
        data = PrintRequestSerializer(data=request.data)
        data.is_valid(raise_exception=True)
        job = services.print_labels(actor=get_actor(request), **data.validated_data)
        job = self.get_queryset().get(pk=job.pk)
        return Response(PrintJobSerializer(job).data, status=status.HTTP_201_CREATED)

    @extend_schema(request=PrintRequestSerializer, responses=PDF)
    @action(detail=False, methods=["post"])
    def preview(self, request):
        """The labels as they would print, as a PDF. Nothing is recorded."""
        data = PrintRequestSerializer(data=request.data)
        data.is_valid(raise_exception=True)
        content = services.preview(actor=get_actor(request), **data.validated_data)
        return _pdf(content, "label-preview.pdf", download=False)

    @extend_schema(parameters=[OpenApiParameter("download", bool)], responses=PDF)
    @action(detail=True, methods=["get"])
    def pdf(self, request, pk=None):
        """A job's labels again, exactly as printed (its template version and words)."""
        job = self.get_object()
        download = request.query_params.get("download") == "true"
        return _pdf(services.job_pdf(job), f"labels-{job.number}.pdf", download=download)


# ---------------------------------------------------------------- out of date


STATUS_ROW = {
    "branch": serializers.UUIDField(),
    "variant": serializers.UUIDField(),
    "product": serializers.UUIDField(),
    "name": serializers.CharField(),
    "current_price": serializers.CharField(allow_null=True),
    "currency": serializers.CharField(allow_null=True),
}
LABEL_STATUS = inline_serializer(
    "LabelStatus",
    {
        "out_of_date_count": serializers.IntegerField(),
        "never_printed_count": serializers.IntegerField(),
        "out_of_date": inline_serializer(
            "OutOfDateLabel",
            {
                **STATUS_ROW,
                "printed_price": serializers.CharField(allow_null=True),
                "printed_at": serializers.DateTimeField(),
                "print_job": serializers.IntegerField(),
                "changed_at": serializers.DateTimeField(),
            },
            many=True,
        ),
        "never_printed": inline_serializer("NeverPrintedLabel", STATUS_ROW, many=True),
    },
)


class LabelStatusView(APIView):
    """Shelf labels showing an old price, and products never printed, for the branches you
    may print for (step 7.1, doc 22 §5.3). Reprinting or marking done clears an entry."""

    required_permissions = {"GET": services.PRINT}

    @extend_schema(parameters=[OpenApiParameter("branch", str)], responses=LABEL_STATUS)
    def get(self, request):
        return Response(
            services.label_status(get_actor(request), branch=request.query_params.get("branch"))
        )


class MarkDoneSerializer(serializers.Serializer):
    branch = serializers.UUIDField()
    variants = serializers.ListField(
        child=serializers.UUIDField(), min_length=1, max_length=services.MAX_LINES
    )
    reason = serializers.CharField(max_length=200, required=False, allow_blank=True)


class MarkDoneView(APIView):
    """Out-of-date labels dealt with without reprinting, for example the new price written
    on by hand. Audited."""

    required_permissions = {"POST": services.PRINT}

    @extend_schema(
        request=MarkDoneSerializer,
        responses=inline_serializer("MarkedDone", {"marked": serializers.IntegerField()}),
    )
    def post(self, request):
        data = MarkDoneSerializer(data=request.data)
        data.is_valid(raise_exception=True)
        values = dict(data.validated_data)
        marked = services.mark_done(
            actor=get_actor(request),
            branch=str(values.pop("branch")),
            variants=values["variants"],
            reason=values.get("reason", ""),
        )
        return Response({"marked": marked})
