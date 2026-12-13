from django.core.management.base import BaseCommand

from cc.licensing import services


class Command(BaseCommand):
    help = (
        "List running installations that need a person (step 8.6): no check-in for 26 hours, "
        "a backup older than 26 hours, or a restore check that failed or is overdue. Exits 1 "
        "when there is anything, so a scheduler can raise it."
    )

    def handle(self, *args, **options):
        problems = services.attention()
        for installation, problem in problems:
            self.stdout.write(f"{installation}\t{problem}")
        if not problems:
            self.stdout.write("Nothing needs attention.")
            return
        raise SystemExit(1)
