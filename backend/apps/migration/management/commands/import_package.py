import json

from django.core.management.base import BaseCommand, CommandError

from apps.migration import package


class Command(BaseCommand):
    help = (
        "Import a migration package into this installation, which must not have the business "
        "yet, and reconcile it. All or nothing."
    )

    def add_arguments(self, parser):
        parser.add_argument("path")
        parser.add_argument("--database", default="default")

    def handle(self, *args, path, database, **options):
        with open(path, "rb") as source:
            try:
                report = package.import_package(source, using=database)
            except package.PackageError as exc:
                raise CommandError("; ".join(exc.problems)) from exc
        self.stdout.write(json.dumps(report, indent=2, sort_keys=True))
        self.stdout.write("Imported and reconciled. People set new passwords to sign in.")
