import json

from django.core.management.base import BaseCommand, CommandError

from ... import hosted


class Command(BaseCommand):
    help = (
        "Hosted installations (step 8.6): the restore check. Opens a sealed backup into this "
        "process's database, which must be an empty one named *_drill (deploy/backup.py makes "
        "it), and compares the business totals. Prints the result as JSON; exits 1 if they "
        "differ."
    )

    def add_arguments(self, parser):
        parser.add_argument("backup", help="The .dump.sealed file")

    def handle(self, *args, backup, **options):
        try:
            result = hosted.drill(backup)
        except hosted.HostedBackupError as exc:
            raise CommandError(f"Restore check failed: {exc}") from exc
        self.stdout.write(json.dumps(result))
        if not result["ok"]:
            raise CommandError("Restore check failed: the totals differ from the backup.")
