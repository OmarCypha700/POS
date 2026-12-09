import hashlib
import tempfile
import uuid
from datetime import datetime

from django.http import FileResponse
from django.utils import timezone
from django.utils.dateparse import parse_date, parse_datetime
from drf_spectacular.types import OpenApiTypes
from drf_spectacular.utils import (
    OpenApiParameter,
    OpenApiResponse,
    extend_schema,
    extend_schema_field,
    inline_serializer,
)
from rest_framework import mixins, serializers, viewsets
from rest_framework.decorators import action as route
from rest_framework.response import Response

from apps.platform_core.context import current_tenant_id
from apps.platform_core.errors import DomainError, PermissionDeniedError
from apps.platform_core.policy import get_actor, scope_branch_ids

from .. import export as audit_export
from .. import names as names_registry
from .. import sentences
from .. import services as audit
from ..models import AuditEvent


class ChangeSerializer(serializers.Serializer):
    field = serializers.CharField()
    label = serializers.CharField()
    before = serializers.CharField(allow_null=True)
    after = serializers.CharField(allow_null=True)


class AuditEventSerializer(serializers.ModelSerializer):
    """An audit event with what a reader needs (step 5.3): a plain sentence, who did it,
    where, on which device, and what changed in words. The raw values stay alongside."""

    sentence = serializers.SerializerMethodField()
    area = serializers.SerializerMethodField()
    actor_name = serializers.SerializerMethodField()
    branch_name = serializers.SerializerMethodField()
    device_name = serializers.SerializerMethodField()
    target_name = serializers.SerializerMethodField()
    changes = serializers.SerializerMethodField()

    class Meta:
        model = AuditEvent
        fields = [
            "id",
            "seq",
            "occurred_at",
            "action",
            "area",
            "sentence",
            "target_type",
            "target_id",
            "target_name",
            "actor_membership_id",
            "actor_name",
            "device_id",
            "device_name",
            "branch_id",
            "branch_name",
            "approval_request_id",
            "before",
            "after",
            "changes",
            "reason",
            "correlation_id",
            "hash",
        ]
        read_only_fields = fields

    @property
    def _names(self):
        return self.context["names"]

    def get_sentence(self, obj) -> str:
        return sentences.sentence(obj, self._names)

    def get_area(self, obj) -> str | None:
        return sentences.area_of(obj.action)

    def get_actor_name(self, obj) -> str | None:
        return self._names.get("person", obj.actor_membership_id)

    def get_branch_name(self, obj) -> str | None:
        return self._names.get("branch", obj.branch_id)

    def get_device_name(self, obj) -> str | None:
        return self._names.get("device", obj.device_id)

    def get_target_name(self, obj) -> str | None:
        return self._names.target(obj)

    @extend_schema_field(ChangeSerializer(many=True))
    def get_changes(self, obj):
        return sentences.changes(obj, self._names)


def _bound(text, end):
    """A date (the whole day, in the server's time zone) or a full date-time."""
    if not text:
        return None
    try:
        day = parse_date(text) if len(text) == 10 else None
        moment = None if day else parse_datetime(text)
    except ValueError:
        day = moment = None
    if day is not None:
        moment = datetime.combine(day, datetime.max.time() if end else datetime.min.time())
    if moment is None:
        raise DomainError("Use a date like 2026-12-05.", code="invalid_value")
    if timezone.is_naive(moment):
        moment = timezone.make_aware(moment)
    return moment


def _uuid(text):
    try:
        return uuid.UUID(text)
    except ValueError:
        raise DomainError("That is not a valid id.", code="invalid_value") from None


FILTERS = [
    OpenApiParameter("area", OpenApiTypes.STR, description="Kind of action, e.g. sales or stock"),
    OpenApiParameter("action", OpenApiTypes.STR, description="One action code"),
    OpenApiParameter("actor", OpenApiTypes.UUID, description="Who did it (membership id)"),
    OpenApiParameter("branch", OpenApiTypes.UUID),
    OpenApiParameter("target_type", OpenApiTypes.STR, description="Comma-separated for several"),
    OpenApiParameter("target_id", OpenApiTypes.STR, description="Comma-separated for several"),
    OpenApiParameter("from", OpenApiTypes.STR, description="Date or date-time, inclusive"),
    OpenApiParameter("to", OpenApiTypes.STR, description="Date or date-time, inclusive"),
]


class AuditEventViewSet(mixins.ListModelMixin, mixins.RetrieveModelMixin, viewsets.GenericViewSet):
    """The audit log (steps 1.x, 5.3): newest first. Branch-limited viewers see only events
    of their branches (D-P4); business-wide events (products, roles, settings) are not
    theirs."""

    serializer_class = AuditEventSerializer
    pagination_ordering = "-seq"
    isolation_model = AuditEvent
    required_permissions = {
        "list": "audit.event.view",
        "retrieve": "audit.event.view",
        "filters": "audit.event.view",
        "export": "audit.event.export",
    }

    def _scoped(self):
        qs = AuditEvent.objects.all()
        branches = scope_branch_ids(get_actor(self.request), "audit.event.view")
        if branches is not None:
            qs = qs.filter(branch_id__in=branches)
        return qs

    def get_queryset(self):
        if getattr(self, "swagger_fake_view", False):
            return AuditEvent.all_tenants.none()
        qs = self._scoped()
        if self.action != "list":
            return qs
        params = self.request.query_params
        for param, field in (
            ("action", "action"),
            ("target_type", "target_type"),
            ("target_id", "target_id"),
            ("actor", "actor_membership_id"),
            ("branch", "branch_id"),
        ):
            # Several values, comma-separated: a product's trail is the product and its sizes.
            values = [v for v in params.get(param, "").split(",") if v]
            if values and field.endswith("_id") and field != "target_id":
                values = [_uuid(v) for v in values]
            if values:
                qs = qs.filter(**{f"{field}__in": values})
        if params.get("area"):
            codes = [
                code for code, (area, _) in sentences.ACTIONS.items() if area == params["area"]
            ]
            qs = qs.filter(action__in=codes)
        start, end = _bound(params.get("from"), False), _bound(params.get("to"), True)
        if start:
            qs = qs.filter(occurred_at__gte=start)
        if end:
            qs = qs.filter(occurred_at__lte=end)
        return qs

    def get_serializer(self, *args, **kwargs):
        events = args[0] if args else []
        if not isinstance(events, (list, tuple)):
            events = [events]
        kwargs.setdefault("context", self.get_serializer_context())
        kwargs["context"]["names"] = sentences.Names(events)
        return super().get_serializer(*args, **kwargs)

    @extend_schema(parameters=FILTERS)
    def list(self, request, *args, **kwargs):
        return super().list(request, *args, **kwargs)

    @extend_schema(
        responses=inline_serializer(
            "AuditFilters",
            {
                "areas": serializers.ListField(child=serializers.DictField()),
                "actions": serializers.ListField(child=serializers.DictField()),
                "people": serializers.ListField(child=serializers.DictField()),
                "branches": serializers.ListField(child=serializers.DictField()),
            },
        )
    )
    @route(detail=False, methods=["get"])
    def filters(self, request):
        """What the viewer's filters offer: kinds of action, and the people and branches that
        appear in the events this person may see."""
        qs = self._scoped()
        people = set(
            qs.exclude(actor_membership_id=None)
            .values_list("actor_membership_id", flat=True)
            .distinct()
        )
        branches = set(qs.exclude(branch_id=None).values_list("branch_id", flat=True).distinct())
        found = sentences.names_registry.resolve({"person": people, "branch": branches})

        def listed(kind):
            return sorted(
                ({"id": i, "name": n} for i, n in found[kind].items()),
                key=lambda r: r["name"].lower(),
            )

        return Response(
            {
                "areas": [{"code": code, "label": text} for code, text in sentences.AREAS.items()],
                "actions": [
                    {"code": code, "area": area}
                    for code, (area, _) in sorted(sentences.ACTIONS.items())
                ],
                "people": listed("person"),
                "branches": listed("branch"),
            }
        )

    @extend_schema(
        parameters=[
            OpenApiParameter(
                "from", OpenApiTypes.STR, required=True, description="First day (or date-time)"
            ),
            OpenApiParameter(
                "to", OpenApiTypes.STR, required=True, description="Last day (or date-time)"
            ),
        ],
        responses={(200, "application/zip"): OpenApiResponse(response=OpenApiTypes.BINARY)},
    )
    @route(detail=False, methods=["get"])
    def export(self, request):
        """Download the audit log for a period, up to a year (step 5.4): a zip with a readable
        CSV, every entry with its fingerprint, a manifest and the checker. The whole chain is
        needed to prove it, so only people with access to the whole business may download."""
        actor = get_actor(request)
        if scope_branch_ids(actor, "audit.event.export") is not None:
            raise PermissionDeniedError(
                "Downloading the audit log needs access to the whole business.",
                code="whole_business_only",
            )
        start = _bound(request.query_params.get("from"), False)
        end = _bound(request.query_params.get("to"), True)
        audit_export.check_period(start, end)
        tenant_id = str(current_tenant_id())
        business = names_registry.resolve({"target:tenant": {tenant_id}})["target:tenant"]
        out = tempfile.TemporaryFile()
        manifest = audit_export.export_audit(
            tenant_id, start=start, end=end, business_name=business.get(tenant_id, ""), out=out
        )
        out.seek(0)
        digest = hashlib.sha256(out.read()).hexdigest()
        out.seek(0)
        # Noted in the log itself, with the zip's own fingerprint and the last entry's, so a
        # copy can later be compared with what was downloaded.
        audit.record(
            action="audit.exported",
            target_type="tenant",
            target_id=tenant_id,
            actor=actor,
            after={
                "from": manifest["period"]["from"],
                "to": manifest["period"]["to"],
                "first_seq": manifest["first_seq"],
                "last_seq": manifest["last_seq"],
                "count": manifest["count"],
                "last_hash": manifest["last_hash"],
                "sha256": digest,
            },
        )
        name = f"audit-{start:%Y-%m-%d}-to-{end:%Y-%m-%d}.zip"
        response = FileResponse(
            out, as_attachment=True, filename=name, content_type="application/zip"
        )
        response["X-Content-SHA256"] = digest
        return response
