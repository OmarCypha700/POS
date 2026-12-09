import logging
import os
from logging.handlers import RotatingFileHandler
from pathlib import Path

from django.conf import settings
from django.core.management import call_command
from django.core.management.base import BaseCommand, CommandError

from apps.organisations import services as orgs


class Command(BaseCommand):
    help = (
        "Serve a local server's API and app from one process with Waitress (step 4B.1). "
        "Tills reach it through the HTTPS front (step 4B.2); --host 0.0.0.0 listens on the "
        "shop's network directly."
    )

    def add_arguments(self, parser):
        parser.add_argument("--host", default=os.environ.get("LOCAL_HOST", "127.0.0.1"))
        parser.add_argument("--port", type=int, default=int(os.environ.get("LOCAL_PORT", 8000)))
        parser.add_argument("--threads", type=int, default=8)
        parser.add_argument("--no-migrate", action="store_true")

    def handle(self, *args, host, port, threads, no_migrate, **options):
        if settings.DEPLOYMENT_MODE != "local":
            raise CommandError("Local server settings are not active: use `localserver.py serve`.")
        if not (Path(settings.FRONTEND_DIST) / "index.html").is_file():
            raise CommandError(
                f"No built app at {settings.FRONTEND_DIST}. Build it: cd frontend; npm run build"
            )
        if not no_migrate:
            call_command("migrate", interactive=False, verbosity=0)
        if orgs.tenant_count() == 0:
            raise CommandError("This server has no business yet: run `localserver.py setup` first.")

        from django.core.wsgi import get_wsgi_application
        from waitress import serve

        application = get_wsgi_application()
        # After get_wsgi_application(): Django's setup there configures logging afresh.
        log_file = self._log_to_file()

        self.stdout.write(self.style.SUCCESS(f"Local server running at http://{host}:{port}/"))
        self.stdout.write("Press Ctrl+C to stop.")
        if log_file:
            self.stdout.write(f"Log: {log_file}")
        proxy = {}
        if getattr(settings, "SECURE_PROXY_SSL_HEADER", None):
            # The HTTPS front on this PC says which requests came over HTTPS. Waitress drops
            # that header from anyone it does not trust, so trust it from this PC only.
            proxy = {"trusted_proxy": "127.0.0.1", "trusted_proxy_headers": {"x-forwarded-proto"}}
        serve(application, host=host, port=port, threads=threads, **proxy)

    def _log_to_file(self):
        """Also log to LOCAL_LOG_DIR/app.log: run as a Windows task (step 4B.3) the server
        has no console. 5 files of 10 MB at most."""
        folder = getattr(settings, "LOCAL_LOG_DIR", None)
        if not folder:
            return None
        Path(folder).mkdir(parents=True, exist_ok=True)
        path = Path(folder) / "app.log"
        handler = RotatingFileHandler(path, maxBytes=10 * 1024**2, backupCount=5, encoding="utf-8")
        root = logging.getLogger()
        if root.handlers:
            handler.setFormatter(root.handlers[0].formatter)
            for f in root.handlers[0].filters:
                handler.addFilter(f)
        root.addHandler(handler)
        return path
