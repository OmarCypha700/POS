import json

from django.core.management.base import BaseCommand, CommandError

from cc.provisioning import services
from cc.registry.models import Installation

from ._staff import ask_code, refuse_terminal, staff_member


class Command(BaseCommand):
    help = (
        "Print the provisioning spec of a dedicated installation, secrets included, for "
        "deploy/provision.py on its VPS. Run it on this server and pipe it straight over ssh:\n"
        "  manage.py provisioning_spec SLUG --staff YOU | ssh VPS sudo python3 "
        "/srv/acpos/deploy/provision.py apply --dry-run -\n"
        "then again without --dry-run. Re-running is safe: the secrets are kept in the vault."
    )

    def add_arguments(self, parser):
        parser.add_argument("slug")
        parser.add_argument("--staff", required=True, help="Your staff user name")

    def handle(self, slug, staff, **options):
        refuse_terminal()
        installation = Installation.objects.select_related("customer", "vps").filter(slug=slug)
        installation = installation.first()
        if installation is None:
            raise CommandError(f"No installation called {slug}.")
        user = staff_member(staff)
        try:
            spec = services.provisioning_spec(installation, by=user, code=ask_code(staff))
        except services.ProvisioningError as exc:
            raise CommandError(str(exc)) from None
        self.stdout.write(json.dumps(spec, indent=2, ensure_ascii=False))
