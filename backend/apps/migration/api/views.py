import tempfile

from django.http import FileResponse
from drf_spectacular.types import OpenApiTypes
from drf_spectacular.utils import OpenApiResponse, extend_schema
from rest_framework.views import APIView

from apps.audit import services as audit
from apps.platform_core.context import current_tenant_id
from apps.platform_core.policy import get_actor

from .. import package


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
