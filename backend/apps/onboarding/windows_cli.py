"""Shared by the commands that install and run the local server as Windows tasks (4B.3)."""

import sys
from pathlib import Path

from django.conf import settings
from django.core.management.base import BaseCommand, CommandError

from . import windows


def layout(*, app_port=8000, backup_at="02:00"):
    backend = Path(settings.BASE_DIR)
    return windows.Layout(
        python=Path(sys.executable),
        backend=backend,
        caddy=Path(settings.CADDY_EXE),
        tls_dir=Path(settings.LOCAL_TLS_DIR),
        log_dir=Path(settings.LOCAL_LOG_DIR),
        backup_dir=Path(settings.BACKUP_DIR),
        app_port=app_port,
        backup_at=backup_at,
    )


class WindowsCommand(BaseCommand):
    def add_arguments(self, parser):
        parser.add_argument(
            "--dry-run", action="store_true", help="Show what would be done; change nothing"
        )

    def require_admin(self, dry_run):
        if settings.DEPLOYMENT_MODE != "local":
            raise CommandError("Local server settings are not active: use localserver.py.")
        if dry_run:
            return
        if sys.platform != "win32":
            raise CommandError("This installs Windows tasks: run it on the Windows server PC.")
        if not windows.is_admin():
            raise CommandError(
                "Run this in a PowerShell opened with 'Run as administrator'. Nothing was changed."
            )

    def run_steps(self, steps, dry_run):
        try:
            windows.run(steps, write=self.stdout.write, dry_run=dry_run)
        except windows.InstallError as exc:
            raise CommandError(str(exc)) from exc
