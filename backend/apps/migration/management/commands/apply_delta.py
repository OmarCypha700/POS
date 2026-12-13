import json

from django.core.management.base import BaseCommand, CommandError

from apps.migration import delta, package
from apps.migration.management import report_options


class Command(BaseCommand):
    help = (
        "Apply a delta package onto a business imported here earlier, and reconcile the whole "
        "business. All or nothing, and safe to run again."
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
                report = delta.apply_delta(
                    source, using=database, dry_run=dry_run, explanations=explained
                )
            except package.PackageError as exc:
                report_options.write(self, getattr(exc, "report", None), options["report"])
                raise CommandError("; ".join(exc.problems)) from exc
        report.pop("totals", None)
        written = report.pop("report", None)
        self.stdout.write(json.dumps(report, indent=2, sort_keys=True))
        report_options.write(self, written, options["report"])
        if report["already_applied"]:
            self.stdout.write("This delta was already applied. Nothing changed.")
        elif dry_run:
            self.stdout.write("Dry run: it would apply and reconcile. Nothing was kept.")
        else:
            self.stdout.write("Applied and reconciled.")
