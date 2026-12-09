from django.conf import settings
from django.core.management.base import BaseCommand, CommandError

from ... import backups


class Command(BaseCommand):
    help = (
        "Back up the local server's database (step 4B.1): a dump plus its checksum and the "
        "business totals, then keep only the newest --keep backups. Safe while tills sell."
    )

    def add_arguments(self, parser):
        parser.add_argument("--dir", default=None, help="Backup folder (default BACKUP_DIR)")
        parser.add_argument("--keep", type=int, default=None, help="How many to keep")

    def handle(self, *args, dir, keep, **options):
        keep = keep if keep is not None else getattr(settings, "BACKUP_KEEP", 14)
        try:
            path = backups.backup(dir, keep=keep)
        except backups.BackupError as exc:
            raise CommandError(f"Backup failed: {exc}") from exc
        size = path.stat().st_size / 1024 / 1024
        self.stdout.write(self.style.SUCCESS(f"Backed up to {path} ({size:.1f} MB)."))
        self.stdout.write(f"{len(backups.backups(path.parent))} backups kept in {path.parent}.")
