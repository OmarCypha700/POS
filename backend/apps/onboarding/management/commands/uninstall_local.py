from ... import windows
from ...windows_cli import WindowsCommand


class Command(WindowsCommand):
    help = (
        "Remove the local server's Windows tasks and firewall rule (step 4B.3). The database, "
        "backups, certificates, logs and the program are all kept."
    )

    def handle(self, *args, dry_run, **options):
        self.require_admin(dry_run)
        self.stdout.write("Would do:" if dry_run else "Removing:")
        self.run_steps(windows.uninstall_steps(), dry_run)
        if not dry_run:
            self.stdout.write(
                self.style.SUCCESS(
                    "Removed. The data, backups and certificates are kept; `localserver.py "
                    "install` puts the server back."
                )
            )
