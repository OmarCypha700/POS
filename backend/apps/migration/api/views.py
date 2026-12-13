import tempfile

from django.http import FileResponse, JsonResponse
from drf_spectacular.types import OpenApiTypes
from drf_spectacular.utils import OpenApiResponse, extend_schema, inline_serializer
from rest_framework import serializers
from rest_framework.response import Response
from rest_framework.views import APIView

from apps.audit import services as audit
from apps.platform_core.context import current_tenant_id
from apps.platform_core.errors import NotFoundError
from apps.platform_core.policy import get_actor

from .. import package, report


class DataExportView(APIView):
    """Download all of the business's data as a migration package (step 3.7): one file per
    kind of record, a manifest with counts, checksums and totals, and the result of the
    package's own validation. Built while you wait; very large businesses get a background
    export in Phase 9."""

    required_permissions = {"GET": "migration.data.export"}

    @extend_schema(
        responses={(200, "application/zip"): OpenApiResponse(response=OpenApiTypes.BINARY)}
    )
    def get(self, request):
        tenant_id = current_tenant_id()
        out = tempfile.TemporaryFile()
        manifest = package.export_package(tenant_id, out)
        audit.record(
            action="data.exported",
            target_type="tenant",
            target_id=str(tenant_id),
            actor=get_actor(request),
            after={
                "migration_id": manifest["migration_id"],
                "counts": {e["entity"]: e["count"] for e in manifest["entities"]},
            },
        )
        name = f"acpos-migration-{manifest['migration_id']}.zip"
        return FileResponse(out, as_attachment=True, filename=name, content_type="application/zip")


class MoveReportView(APIView):
    """The reconciliation report of the business's last move (step 9.6): what was moved, the
    totals on both servers and whether they match. It holds no records, only how many and how
    much. Null for a business that was never moved. It can be read while the business is
    frozen, so the server it left still shows it."""

    required_permissions = {"GET": "migration.data.export"}

    @extend_schema(
        responses=inline_serializer(
            "MoveReportResponse", {"report": serializers.DictField(allow_null=True)}
        )
    )
    def get(self, request):
        data = report.latest()
        return Response({"report": report.summary(data) if data else None})


class MoveReportFileView(APIView):
    """The whole report as a file to keep, with every count, total and checksum."""

    required_permissions = {"GET": "migration.data.export"}

    @extend_schema(responses={(200, "application/json"): OpenApiTypes.OBJECT})
    def get(self, request):
        data = report.latest()
        if data is None:
            raise NotFoundError("There is no move report for this business.")
        response = JsonResponse(data, json_dumps_params={"indent": 2, "sort_keys": True})
        name = f"acpos-move-report-{data['package']['migration_id']}.json"
        response["Content-Disposition"] = f'attachment; filename="{name}"'
        return response
