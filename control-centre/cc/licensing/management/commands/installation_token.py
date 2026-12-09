"""Make a new check-in token for an installation (the old one stops working). Shown once:
it goes into the installation's settings as CONTROL_CENTRE_TOKEN."""

import getpass

from django.core.management.base import BaseCommand, CommandError

from cc.licensing import services
from cc.registry.models import Installation


class Command(BaseCommand):
    help = "Make a new check-in token for an installation."

    def add_arguments(self, parser):
        parser.add_argument("slug")

    def handle(self, slug, **options):
        installation = Installation.objects.filter(slug=slug).first()
        if installation is None:
            raise CommandError(f"No installation called {slug}.")
        token = services.new_token(installation, by=f"server:{getpass.getuser()}")
        self.stdout.write(
            f"Check-in token for {installation} (shown once; any older token has stopped "
            f"working):\n\n    {token}\n"
        )
