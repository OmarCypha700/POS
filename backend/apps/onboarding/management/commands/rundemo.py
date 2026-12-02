import os
from pathlib import Path

from django.conf import settings
from django.core.management import call_command
from django.core.management.base import BaseCommand, CommandError


class Command(BaseCommand):
    help = "Serve the API and the built frontend from one process with Waitress (demo hosting)."

    def add_arguments(self, parser):
        parser.add_argument("--host", default=os.environ.get("DEMO_HOST", "127.0.0.1"))
        parser.add_argument(
            "--port",
            type=int,
            default=int(os.environ.get("PORT", os.environ.get("DEMO_PORT", 8000))),
        )
        parser.add_argument("--threads", type=int, default=8)
        parser.add_argument("--seed", action="store_true", help="Create demo data if missing.")
        parser.add_argument("--no-migrate", action="store_true")

    def handle(self, *args, host, port, threads, seed, no_migrate, **options):
        dist = getattr(settings, "FRONTEND_DIST", None)
        if dist is None:
            raise CommandError(
                "Demo settings are not active. Run `python demo.py serve`, or set "
                "DJANGO_SETTINGS_MODULE=config.settings.demo."
            )
        if not (Path(dist) / "index.html").is_file():
            raise CommandError(
                f"No built frontend at {dist}. Build it first: cd frontend; npm install; "
                "npm run build"
            )
        if not no_migrate:
            call_command("migrate", interactive=False, verbosity=0)
        if seed:
            call_command("seed_demo")

        from django.core.wsgi import get_wsgi_application
        from waitress import serve

        shown = "localhost" if host in ("127.0.0.1", "0.0.0.0") else host  # noqa: S104
        self.stdout.write(self.style.SUCCESS(f"Demo running at http://{shown}:{port}/"))
        self.stdout.write("Press Ctrl+C to stop.")
        serve(get_wsgi_application(), host=host, port=port, threads=threads)
