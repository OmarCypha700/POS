from ... import windows
from ...windows_cli import WindowsCommand


class Command(WindowsCommand):
    help = "Start or stop the installed local server and its HTTPS front (step 4B.3)."

    def add_arguments(self, parser):
        parser.add_argument("action", choices=["start", "stop"])
        super().add_arguments(parser)

    def handle(self, *args, action, dry_run, **options):
        self.require_admin(dry_run)
        steps = windows.start_steps() if action == "start" else windows.stop_steps()
        self.run_steps(steps, dry_run)
        if not dry_run:
            self.stdout.write(self.style.SUCCESS("Started." if action == "start" else "Stopped."))
