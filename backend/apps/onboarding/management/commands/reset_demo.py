import os
from pathlib import Path

from django.conf import settings
from django.core.management import call_command
from django.core.management.base import BaseCommand, CommandError
from django.db import connections


class Command(BaseCommand):
    help = "Delete the demo SQLite database and recreate it with fresh demo data."

    def add_arguments(self, parser):
        parser.add_argument("--yes", action="store_true", help="Confirm deleting all demo data.")
        parser.add_argument("--password", help="Password for the new demo accounts.")

    def handle(self, *args, yes, password, **options):
        db = settings.DATABASES["default"]
        if getattr(settings, "FRONTEND_DIST", None) is None:
            raise CommandError(
                "reset_demo only runs with the demo settings (python demo.py reset)."
            )
        if "sqlite" not in db["ENGINE"]:
            raise CommandError("reset_demo only resets SQLite demo databases.")
        if not yes:
            raise CommandError(
                f"This deletes every record in {db['NAME']}. Stop the demo server, then rerun "
                "with --yes."
            )
        connections.close_all()
        path = Path(db["NAME"])
        for suffix in ("", "-wal", "-shm", "-journal"):
            candidate = Path(f"{path}{suffix}")
            if candidate.exists():
                try:
                    candidate.unlink()
                except PermissionError as exc:
                    raise CommandError(
                        f"{candidate} is in use. Stop the demo server first."
                    ) from exc
        self.stdout.write(f"Deleted {path}.")
        call_command("migrate", interactive=False, verbosity=0)
        call_command("seed_demo", password=password or os.environ.get("DEMO_PASSWORD"))
