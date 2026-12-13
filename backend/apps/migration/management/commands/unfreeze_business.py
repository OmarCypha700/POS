import uuid

from django.core.management.base import BaseCommand, CommandError

from apps.migration import freeze, package


class Command(BaseCommand):
    help = "Call a move off: open a frozen business again and apply what its tills sent meanwhile."

    def add_arguments(self, parser):
        parser.add_argument("tenant_id", type=uuid.UUID)
        parser.add_argument("--dry-run", action="store_true", help="check it all, keep nothing")

    def handle(self, *args, tenant_id, dry_run, **options):
        try:
            done = freeze.unfreeze(tenant_id, dry_run=dry_run)
        except package.PackageError as exc:
            raise CommandError("; ".join(exc.problems)) from exc
        held = ", ".join(f"{n} {s}" for s, n in sorted(done["held"].items())) or "none"
        opened = "would open again" if dry_run else "is open again"
        self.stdout.write(f"{done['business']} {opened}. Held events applied: {held}.")
