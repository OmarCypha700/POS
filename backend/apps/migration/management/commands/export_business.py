from django.core.management.base import BaseCommand, CommandError
from django.utils import timezone

from apps.migration import freeze, held, package


class Command(BaseCommand):
    help = (
        "Export one business (tenant) as a migration package. With --since PACKAGE, export only "
        "what changed after that earlier package (a delta). With --held-only, export the events "
        "held for a moved business since its last delta (for apply_held)."
    )

    def add_arguments(self, parser):
        parser.add_argument("tenant_id")
        parser.add_argument("path")
        parser.add_argument(
            "--since", metavar="PACKAGE", help="an earlier package of this business: export a delta"
        )
        parser.add_argument(
            "--held-only", action="store_true", help="only the events held and not applied here"
        )

    def handle(self, *args, tenant_id, path, since=None, held_only=False, **options):
        # Taken before the export reads: anything arriving after this is not in it.
        started = timezone.now()
        if held_only:
            with open(path, "w", encoding="utf-8") as out:
                count = held.export_held(tenant_id, out)
            freeze.note_held_exported(tenant_id, started)
            self.stdout.write(f"Exported {count} held events to {path}.")
            return
        base = None
        if since:
            try:
                with open(since, "rb") as earlier:
                    base = package.delta_since(package.read_manifest(earlier))
            except (package.PackageError, OSError, KeyError, ValueError) as exc:
                raise CommandError(f"Cannot read {since}: {exc}") from exc
        try:
            with open(path, "w+b") as out:
                manifest = package.export_package(tenant_id, out, since=base)
        except package.PackageError as exc:
            raise CommandError("; ".join(exc.problems)) from exc
        freeze.note_held_exported(tenant_id, started)
        total = sum(e["count"] for e in manifest["entities"])
        kind = "delta" if base else "package"
        self.stdout.write(
            f"Exported {total} records to {path} as a {kind} ({manifest['migration_id']})."
        )
