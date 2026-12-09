import json

from django.core.management.base import BaseCommand, CommandError

from cc.provisioning import services
from cc.provisioning.models import Removal
from cc.registry.models import Installation

from ._staff import ask_code, staff_member


class Command(BaseCommand):
    help = (
        "Remove a dedicated installation, with two people (ADR-058):\n"
        "  removal request SLUG --staff A --reason '...'   once it has been leaving\n"
        "  removal confirm ID --staff B                    B is someone else; after the hold\n"
        "  removal spec ID --staff B | ssh VPS sudo python3 /srv/acpos/deploy/provision.py "
        "remove -\n"
        "  removal finish ID --staff B                     after provision.py has run\n"
        "  removal cancel ID --staff A --reason '...'\n"
        "  removal list"
    )

    def add_arguments(self, parser):
        parser.add_argument(
            "action", choices=["request", "confirm", "spec", "finish", "cancel", "list"]
        )
        parser.add_argument("target", nargs="?", help="Installation slug (request) or request id")
        parser.add_argument("--staff")
        parser.add_argument("--reason", default="")

    def handle(self, action, target, staff, reason, **options):
        if action == "list":
            return self._list()
        if not (target and staff):
            raise CommandError("Give the installation or request, and --staff.")
        user = staff_member(staff)
        try:
            if action == "request":
                installation = Installation.objects.filter(slug=target).first()
                if installation is None:
                    raise CommandError(f"No installation called {target}.")
                removal = services.request_removal(
                    installation, by=user, code=ask_code(staff), reason=reason
                )
                self.stdout.write(
                    f"Removal request {removal.pk} made. Someone else must confirm it after "
                    f"{installation.hold_until}."
                )
                return
            removal = self._removal(target)
            if action == "confirm":
                services.confirm_removal(removal, by=user, code=ask_code(staff))
                self.stdout.write(f"Confirmed. Next: removal spec {removal.pk} | ssh ...")
            elif action == "spec":
                spec = services.removal_spec(removal, by=user, code=ask_code(staff))
                self.stdout.write(json.dumps(spec, indent=2))
            elif action == "finish":
                services.finish_removal(removal, by=user, code=ask_code(staff), note=reason)
                self.stdout.write(f"{removal.installation} is removed; its secrets are gone.")
            elif action == "cancel":
                services.cancel_removal(removal, by=user, reason=reason)
                self.stdout.write("Cancelled.")
        except services.ProvisioningError as exc:
            raise CommandError(str(exc)) from None

    def _removal(self, target):
        removal = None
        if str(target).isdigit():
            removal = Removal.objects.select_related("installation").filter(pk=target).first()
        if removal is None:
            raise CommandError(f"No removal request {target}.")
        return removal

    def _list(self):
        for removal in Removal.objects.select_related("installation", "requested_by")[:50]:
            self.stdout.write(
                f"{removal.pk}\t{removal.installation}\t{removal.state}\t"
                f"asked by {removal.requested_by}\t{removal.requested_at:%Y-%m-%d}"
            )
