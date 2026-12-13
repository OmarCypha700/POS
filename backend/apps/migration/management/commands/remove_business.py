import uuid

from django.core.management.base import BaseCommand, CommandError

from apps.migration import removal


class Command(BaseCommand):
    help = (
        "Delete a business from this installation: the old copy, 30 days after mark_moved, or "
        "an import nobody ever signed in to. It can't be undone. On the shared cloud run it "
        "with host.py manage --as-owner."
    )

    def add_arguments(self, parser):
        parser.add_argument("tenant_id", type=uuid.UUID)
        parser.add_argument("--confirm", metavar="NAME", help="the business's name, exactly")
        parser.add_argument("--dry-run", action="store_true", help="count the rows, keep them")

    def handle(self, *args, tenant_id, confirm, dry_run, **options):
        try:
            result = removal.remove_business(tenant_id, confirm=confirm, dry_run=dry_run)
        except removal.RemovalRefused as exc:
            raise CommandError(str(exc)) from exc
        self.stdout.write(f"{result['business']}: {result['reason']}.")
        for table, count in result["removed"].items():
            self.stdout.write(f"  {table}: {count}")
        total = sum(result["removed"].values())
        if dry_run:
            self.stdout.write(f"Dry run: {total} rows would be deleted. Nothing changed.")
        else:
            self.stdout.write(
                f"Deleted {total} rows. Keep this receipt with the record of the move. Backups "
                "made earlier still hold the business until they are deleted."
            )
