"""python localserver.py manage verify_audit <zip> [<zip> ...]: check audit exports (step 5.4).
The same standard-library checker that comes in every export (apps/audit/verify_audit.py)."""

from django.core.management.base import BaseCommand, CommandError

from apps.audit import verify_audit


class Command(BaseCommand):
    help = "Check one or more audit exports against their fingerprints."

    def add_arguments(self, parser):
        parser.add_argument("exports", nargs="+")

    def handle(self, *args, **options):
        if verify_audit.main(options["exports"]) != 0:
            raise CommandError("Not intact.")
