"""Issue a licence now and write it to a file: for setting up a local server
(`localserver.py setup --licence FILE`) or for a site with no internet
(`manage.py install_licence FILE` on the POS)."""

import getpass
import json
from pathlib import Path

from django.core.management.base import BaseCommand, CommandError

from cc.licensing import services
from cc.registry.models import Installation


class Command(BaseCommand):
    help = "Issue a licence for an installation and write it to a file."

    def add_arguments(self, parser):
        parser.add_argument("slug")
        parser.add_argument("--out", required=True, help="File to write the licence to")

    def handle(self, slug, out, **options):
        installation = Installation.objects.filter(slug=slug).first()
        if installation is None:
            raise CommandError(f"No installation called {slug}.")
        try:
            licence = services.issue(installation, by=f"server:{getpass.getuser()}")
        except services.LicenceError as exc:
            raise CommandError(str(exc)) from None
        Path(out).write_text(json.dumps(licence.document, indent=2) + "\n", encoding="utf-8")
        self.stdout.write(f"Wrote {out}: {licence}.")
