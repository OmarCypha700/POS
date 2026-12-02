import json

from django.core.management.base import BaseCommand, CommandError

from apps.migration import package


class Command(BaseCommand):
    help = "Check a migration package: format, checksums, counts, relationships and totals."

    def add_arguments(self, parser):
        parser.add_argument("path")

    def handle(self, *args, path, **options):
        with open(path, "rb") as source:
            report = package.validate_package(source)
        self.stdout.write(json.dumps(report, indent=2, sort_keys=True))
        if not report["ok"]:
            raise CommandError("The package is not valid.")
