from django.core.management.base import BaseCommand, CommandError

from ... import backups


class Command(BaseCommand):
    help = (
        "Replace the local server's database with a backup (step 4B.1). Stop the server first. "
        "A backup of the current data is made before anything is replaced, and the business "
        "totals are compared with those recorded when the backup was made."
    )

    def add_arguments(self, parser):
        parser.add_argument("file", help="The .dump file (its .json must be beside it)")
        parser.add_argument("--yes", action="store_true", help="Do not ask to confirm")

    def handle(self, *args, file, yes, **options):
        try:
            meta = backups.read_meta(file)
        except backups.BackupError as exc:
            raise CommandError(str(exc)) from exc
        self.stdout.write(f"Backup made {meta['created_at']} of database {meta['database']}.")
        if not yes:
            answer = input("This replaces ALL current data with the backup. Type RESTORE: ")
            if answer.strip() != "RESTORE":
                raise CommandError("Nothing was changed.")
        try:
            safety, problems = backups.restore(file)
        except backups.BackupError as exc:
            raise CommandError(f"Restore failed, nothing was changed: {exc}") from exc
        self.stdout.write(f"The data from before the restore was kept in {safety}.")
        if problems:
            for problem in problems:
                self.stderr.write(problem)
            raise CommandError(
                "Restored, but the totals differ from the backup. Do not start the server; "
                "restore the safety copy above or ask for support."
            )
        self.stdout.write(self.style.SUCCESS("Restored. Every business's totals match the backup."))
