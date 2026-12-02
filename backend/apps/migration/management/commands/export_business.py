from django.core.management.base import BaseCommand

from apps.migration import package


class Command(BaseCommand):
    help = "Export one business (tenant) as a migration package."

    def add_arguments(self, parser):
        parser.add_argument("tenant_id")
        parser.add_argument("path")

    def handle(self, *args, tenant_id, path, **options):
        with open(path, "w+b") as out:
            manifest = package.export_package(tenant_id, out)
        total = sum(e["count"] for e in manifest["entities"])
        self.stdout.write(f"Exported {total} records to {path} ({manifest['migration_id']}).")
