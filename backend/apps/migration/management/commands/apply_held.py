import json

from django.core.management.base import BaseCommand, CommandError

from apps.migration import held, package


class Command(BaseCommand):
    help = (
        "Apply events the old server held after the last delta (export_business --held-only), "
        "once the move is finished. Safe to run again."
    )

    def add_arguments(self, parser):
        parser.add_argument("path")
        parser.add_argument("--dry-run", action="store_true", help="check it all, keep nothing")

    def handle(self, *args, path, dry_run, **options):
        with open(path, encoding="utf-8") as source:
            try:
                done = held.apply_held_file(source, dry_run=dry_run)
            except package.PackageError as exc:
                raise CommandError("; ".join(exc.problems)) from exc
        self.stdout.write(json.dumps(done, indent=2, sort_keys=True))
        if dry_run:
            self.stdout.write("Dry run: nothing was kept.")
