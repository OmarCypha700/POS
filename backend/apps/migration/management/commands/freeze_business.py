import uuid

from django.core.management.base import BaseCommand, CommandError

from apps.migration import freeze, package


class Command(BaseCommand):
    help = (
        "Make a business read-only, to move it (on the server it is leaving). Tills keep "
        "selling; what they send is held, not applied. unfreeze_business calls the move off."
    )

    def add_arguments(self, parser):
        parser.add_argument("tenant_id", type=uuid.UUID)
        parser.add_argument("--dry-run", action="store_true", help="check it all, keep nothing")

    def handle(self, *args, tenant_id, dry_run, **options):
        try:
            name = freeze.freeze(tenant_id, dry_run=dry_run)
        except package.PackageError as exc:
            raise CommandError("; ".join(exc.problems)) from exc
        if dry_run:
            self.stdout.write(f"Dry run: {name} would be frozen. Nothing changed.")
        else:
            self.stdout.write(f"{name} is frozen. Now export the final package.")
