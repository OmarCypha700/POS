import json

from django.core.management.base import BaseCommand, CommandError

from ... import backups, hosted, sealed


class Command(BaseCommand):
    help = (
        "Hosted installations (step 8.6): dump the database and seal it with BACKUP_KEY into "
        "--dir. Run by deploy/backup.py on the VPS, as the migration role. Prints the backup's "
        "info as JSON (time and sizes; nothing private)."
    )

    def add_arguments(self, parser):
        parser.add_argument("--dir", required=True, help="Where to write the sealed files")

    def handle(self, *args, dir, **options):
        try:
            info = hosted.backup(dir)
        except (hosted.HostedBackupError, backups.BackupError, sealed.SealError) as exc:
            raise CommandError(f"Backup failed: {exc}") from exc
        self.stdout.write(json.dumps(info))
