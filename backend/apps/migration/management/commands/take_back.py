from django.core.management.base import BaseCommand, CommandError

from apps.migration import package, removal
from apps.migration.management import report_options


class Command(BaseCommand):
    help = (
        "Undo a move, on the server the business left: replace the old copy with a full package "
        "from the server it moved to (frozen there), then run finish_move. On the shared cloud "
        "run it with host.py manage --as-owner."
    )

    def add_arguments(self, parser):
        parser.add_argument("path")
        parser.add_argument("--confirm", metavar="NAME", help="the business's name, exactly")
        parser.add_argument("--dry-run", action="store_true", help="do it all, keep nothing")
        report_options.add_arguments(parser)

    def handle(self, *args, path, confirm, dry_run, **options):
        report_options.check(options["report"])
        explained = report_options.explanations(options["explanations"])
        try:
            result = removal.take_back(
                path, confirm=confirm, dry_run=dry_run, explanations=explained
            )
        except package.PackageError as exc:
            report_options.write(self, getattr(exc, "report", None), options["report"])
            raise CommandError("; ".join(exc.problems)) from exc
        except removal.RemovalRefused as exc:
            raise CommandError(str(exc)) from exc
        report_options.write(self, result["imported"]["report"], options["report"])
        self.stdout.write(
            f"{result['business']}: the old copy was replaced with the package, and counts, "
            "totals and the audit trail match."
        )
        if dry_run:
            self.stdout.write("Dry run: nothing was kept.")
        else:
            self.stdout.write(
                "Now run finish_move to open it here, then mark_moved on the other server."
            )
