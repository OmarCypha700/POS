import subprocess  # noqa: S404  (pip, with fixed arguments)
import sys
from pathlib import Path

from django.conf import settings
from django.core.management import call_command
from django.core.management.base import CommandError

from apps.onboarding import windows
from apps.onboarding.windows_cli import WindowsCommand

from ... import backups


class Command(WindowsCommand):
    help = (
        "After putting a new version of the program in place (doc 17 §9): stop the server, "
        "back up, install the packages, update the database, start again. If the database "
        "update fails, the backup is restored and the server is left stopped."
    )

    def add_arguments(self, parser):
        super().add_arguments(parser)
        parser.add_argument("--skip-packages", action="store_true")

    def handle(self, *args, dry_run, skip_packages, **options):
        self.require_admin(dry_run)
        if not (Path(settings.FRONTEND_DIST) / "index.html").is_file():
            raise CommandError(f"No built app at {settings.FRONTEND_DIST}. Nothing was changed.")
        requirements = Path(settings.BASE_DIR) / "requirements.txt"
        plan = [
            "Stop the server and HTTPS tasks",
            "Back up the database (label before-update; kept, never pruned)",
            *([] if skip_packages else [f"Install the packages in {requirements}"]),
            "Update the database (migrate); if it fails, restore the backup and stop",
            "Start the server and HTTPS tasks",
        ]
        if dry_run:
            self.stdout.write("Would do:")
            for line in plan:
                self.stdout.write(f"- {line}")
            return

        installed = sys.platform == "win32" and windows.task_states().get(windows.APP_TASK)
        if installed:
            self.run_steps(windows.stop_steps(), dry_run=False)
        self.stdout.write("Backing up…")
        safety = backups.backup(label="before-update")
        self.stdout.write(f"Backup: {safety}")
        if not skip_packages:
            self.stdout.write("Installing packages…")
            result = subprocess.run(  # noqa: S603
                [
                    sys.executable,
                    "-m",
                    "pip",
                    "install",
                    "--disable-pip-version-check",
                    "-q",
                    "-r",
                    str(requirements),
                ],
                check=False,
            )
            if result.returncode != 0:
                raise CommandError(
                    "Installing the packages failed; the database was not changed. Fix the "
                    "problem and run update again (the server is stopped)."
                )
        self.stdout.write("Updating the database…")
        try:
            call_command("migrate", interactive=False, verbosity=0)
        except Exception as exc:
            self.stderr.write(f"The database update failed: {exc}")
            self.stdout.write("Restoring the backup…")
            _safety, problems = backups.restore(safety)
            if problems:
                raise CommandError(
                    "The database update failed AND the restored totals differ. Do not start "
                    "the server; ask for support."
                ) from exc
            raise CommandError(
                "The database update failed; the data is back as it was before the update. "
                "Put the previous version of the program back, then start the server "
                "(localserver.py start)."
            ) from exc
        if installed:
            self.run_steps(windows.start_steps(), dry_run=False)
        self.stdout.write(
            self.style.SUCCESS("Updated." + (" The server is running." if installed else ""))
        )
