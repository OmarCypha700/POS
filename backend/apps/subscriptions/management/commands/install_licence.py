"""Install a licence from a file, for a site with no internet or a first set-up. The file
comes from the control centre (`issue_licence`). A licence that isn't genuine, or is for
another installation, is refused and the one in force stays."""

import json
from pathlib import Path

from django.core.management.base import BaseCommand, CommandError

from ... import licence


class Command(BaseCommand):
    help = "Install a licence file from the control centre."

    def add_arguments(self, parser):
        parser.add_argument("file")

    def handle(self, file, **options):
        if licence.mode() != "required":
            raise CommandError("Licences don't apply to this installation.")
        try:
            document = json.loads(Path(file).read_text(encoding="utf-8"))
        except (OSError, ValueError) as exc:
            raise CommandError(f"Can't read {file}: {exc}") from None
        try:
            found, installed = licence.install(document, source="file")
        except licence.LicenceError as exc:
            raise CommandError(f"Not installed: {exc}") from None
        if installed:
            self.stdout.write(self.style.SUCCESS(f"Installed: {found}."))
        else:
            self.stdout.write(f"Not needed: the licence in force is as new ({found}).")
