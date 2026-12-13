import json
import uuid
from pathlib import Path

from django.core.management.base import BaseCommand, CommandError

from apps.migration import freeze, package


class Command(BaseCommand):
    help = (
        "On the server the business is leaving: keep the new server's reconciliation report, "
        "after checking its totals against this server's own records."
    )

    def add_arguments(self, parser):
        parser.add_argument("tenant_id", type=uuid.UUID)
        parser.add_argument("path", help="the report's .json file")

    def handle(self, *args, tenant_id, path, **options):
        try:
            data = json.loads(Path(path).read_text(encoding="utf-8"))
            freeze.keep_report(tenant_id, data)
        except package.PackageError as exc:
            raise CommandError("; ".join(exc.problems)) from exc
        except (OSError, ValueError) as exc:
            raise CommandError(f"Cannot read {path}: {exc}") from exc
        self.stdout.write("The report matches this server's records and is kept with them.")
