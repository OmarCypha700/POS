import sys
from pathlib import Path

from django.conf import settings
from django.core.management.base import CommandError

from apps.organisations import services as orgs

from ... import local_tls, windows
from ...windows_cli import WindowsCommand, layout


class Command(WindowsCommand):
    help = (
        "Install the local server on this Windows PC (step 4B.3): the app and HTTPS start with "
        "Windows and restart if they stop, a nightly backup, the firewall rule for the shop's "
        "network, and no sleep. Data is never touched. Run again to repair or after changes."
    )

    def add_arguments(self, parser):
        super().add_arguments(parser)
        parser.add_argument("--app-port", type=int, default=8000)
        parser.add_argument("--backup-at", default="02:00", help="Nightly backup time, HH:MM")
        parser.add_argument(
            "--allow-user-python",
            action="store_true",
            help="Python is installed in a user's folder: let LOCAL SERVICE read it",
        )

    def handle(self, *args, dry_run, app_port, backup_at, allow_user_python, **options):
        self.require_admin(dry_run)
        where = layout(app_port=app_port, backup_at=backup_at)
        self._check(where)
        extra = []
        base = Path(sys.base_prefix)
        if windows.in_user_profile(base):
            if not allow_user_python:
                raise CommandError(
                    f"Python is installed in a user's folder ({base}); the server's account "
                    "cannot use it there. Install Python 3.12 'for all users' and make the "
                    "program's .venv with it, or add --allow-user-python. Nothing was changed."
                )
            extra.append(base)

        if not dry_run:
            where.log_dir.mkdir(parents=True, exist_ok=True)
            where.backup_dir.mkdir(parents=True, exist_ok=True)
            # The HTTPS front's settings, with its log in the logs folder.
            where.caddyfile.write_text(
                local_tls.caddyfile(where.tls_dir, app_port=app_port, log_dir=where.log_dir),
                encoding="utf-8",
            )
        self.stdout.write("Would do:" if dry_run else "Installing:")
        self.run_steps(windows.install_steps(where, extra_read=extra), dry_run)
        if dry_run:
            return

        info = local_tls.read_info(where.tls_dir)
        self.stdout.write(self.style.SUCCESS("Installed. The server starts with Windows."))
        for address in [*info["names"], *info["ips"]]:
            self.stdout.write(
                f"Tills open:   https://{address}/   (first: http://{address}/connect/)"
            )
        self.stdout.write(f"Logs:         {where.log_dir}")
        self.stdout.write(f"Backups:      every night at {backup_at}, in {where.backup_dir}")
        lines, warnings = windows.network_report()
        for line in lines:
            self.stdout.write(f"Network:      {line}")
        for warning in warnings:
            self.stdout.write(self.style.WARNING(f"To do: {warning}"))
        self.stdout.write("Check in a minute: localserver.py status")

    def _check(self, where):
        problems = []
        if orgs.tenant_count() == 0:
            problems.append("No business yet: run `localserver.py setup` first.")
        if not (Path(settings.FRONTEND_DIST) / "index.html").is_file():
            problems.append(f"No built app at {settings.FRONTEND_DIST}: cd frontend; npm run build")
        if local_tls.read_info(where.tls_dir) is None:
            problems.append("No certificates: run `localserver.py certificates --ip <address>`.")
        if not where.caddy.is_file():
            problems.append(f"Caddy not found at {where.caddy} (set CADDY_EXE).")
        if problems:
            raise CommandError("Not ready to install:\n- " + "\n- ".join(problems))
