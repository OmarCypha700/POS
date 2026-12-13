import uuid

from django.core.management.base import BaseCommand, CommandError

from apps.migration import freeze, package


class Command(BaseCommand):
    help = (
        "The switch of a move (on the server the business left): tell its tills the new "
        "address. The business must be frozen. It can no longer be opened again here."
    )

    def add_arguments(self, parser):
        parser.add_argument("tenant_id", type=uuid.UUID)
        parser.add_argument("address", help="the new server, such as https://pos.example.com")
        parser.add_argument("--dry-run", action="store_true", help="check it all, keep nothing")

    def handle(self, *args, tenant_id, address, dry_run, **options):
        try:
            done = freeze.mark_moved(tenant_id, address, dry_run=dry_run)
        except package.PackageError as exc:
            raise CommandError("; ".join(exc.problems)) from exc
        if dry_run:
            self.stdout.write(
                f"Dry run: {done['business']} would be marked as moved to {done['moved_to']}."
            )
        else:
            self.stdout.write(f"Tills of {done['business']} are now sent to {done['moved_to']}.")
