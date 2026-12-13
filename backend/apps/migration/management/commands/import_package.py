import json

from django.core.management.base import BaseCommand, CommandError

from apps.migration import package
from apps.migration.management import report_options


class Command(BaseCommand):
    help = (
        "Import a migration package into this installation, which must not have the business "
        "yet, and reconcile it. All or nothing."
    )

    def add_arguments(self, parser):
        parser.add_argument("path")
        parser.add_argument("--database", default="default")
        parser.add_argument("--dry-run", action="store_true", help="check it all, keep nothing")
        report_options.add_arguments(parser)

    def handle(self, *args, path, database, dry_run, **options):
        report_options.check(options["report"])
        explained = report_options.explanations(options["explanations"])
        with open(path, "rb") as source:
            try:
                report = package.import_package(
                    source, using=database, dry_run=dry_run, explanations=explained
                )
            except package.PackageError as exc:
                report_options.write(self, getattr(exc, "report", None), options["report"])
                raise CommandError("; ".join(exc.problems)) from exc
        written = report.pop("report", None)
        report.pop("differences", None)
        report.pop("counts", None)
        self.stdout.write(json.dumps(report, indent=2, sort_keys=True))
        report_options.write(self, written, options["report"])
        if dry_run:
            self.stdout.write("Dry run: it would import and reconcile. Nothing was kept.")
        else:
            self.stdout.write(
                "Imported and reconciled. Nobody can sign in until finish_move is run, after "
                "the last delta."
            )
