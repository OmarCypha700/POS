import getpass
import json
import os
from pathlib import Path

from django.core.management import call_command
from django.core.management.base import BaseCommand, CommandError

from apps.organisations.models import Organisation
from apps.platform_core.errors import DomainError, PermissionDeniedError
from apps.subscriptions import licence
from apps.subscriptions.models import Plan

from ... import services


def licensed_plan(plan, document, *, given):
    """The plan: from the licence where licences apply (ADR-057), else as given. Installs
    the licence. Shared with setup_dedicated."""
    if licence.mode() != "required":
        if given:
            raise CommandError("Licences don't apply here yet: give --plan instead.")
        return plan or "business"
    if document is None:
        raise CommandError("Give the licence from Alfa Calix: the plan comes from it.")
    try:
        found, _ = licence.install(document, source="file")
    except ValueError as exc:
        raise CommandError(f"Can't use the licence: {exc}") from None
    if plan and plan != found.plan:
        raise CommandError(f"The licence is for the {found.plan} plan, not {plan}.")
    return found.plan


class Command(BaseCommand):
    help = (
        "Set up a local server: create its database tables and its one business with the "
        "owner's account and the plan (step 4B.1, decision D-B3). The owner's password is "
        "asked for, or read from LOCAL_OWNER_PASSWORD; it is never shown."
    )

    def add_arguments(self, parser):
        parser.add_argument("--business", required=True, help="The shop's name")
        parser.add_argument("--owner", required=True, help="The owner's full name")
        parser.add_argument("--email")
        parser.add_argument("--phone")
        parser.add_argument("--plan", help="Where licences are off: the plan (default business)")
        parser.add_argument(
            "--licence", help="The licence file from Alfa Calix: the plan comes from it"
        )
        parser.add_argument(
            "--business-type",
            choices=Organisation.BusinessType.values,
            default="",
            help="Sets which features start on (default: all)",
        )
        parser.add_argument("--branch", default="Main branch")
        parser.add_argument("--register", default="Till 1")
        parser.add_argument("--currency", default="GHS")
        parser.add_argument("--timezone", default="Africa/Accra")
        parser.add_argument("--no-migrate", action="store_true")

    def handle(self, *args, business, owner, email, phone, plan, branch, register, **options):
        if not (email or phone):
            raise CommandError("Give the owner's --email or --phone: they sign in with it.")
        if not options["no_migrate"]:
            call_command("migrate", interactive=False, verbosity=0)
        plan = self._plan(plan, options.get("licence"))
        if not Plan.objects.filter(code=plan).exists():
            known = ", ".join(Plan.objects.order_by("code").values_list("code", flat=True))
            raise CommandError(f"Unknown plan {plan!r}. Plans: {known}")
        password = os.environ.get("LOCAL_OWNER_PASSWORD") or self._ask_password()
        try:
            member = services.setup_installation(
                business_name=business,
                owner_name=owner,
                password=password,
                email=email,
                phone=phone,
                plan_code=plan,
                currency=options["currency"],
                timezone=options["timezone"],
                branch_name=branch,
                register_name=register,
                business_type=options["business_type"],
            )
        except (DomainError, PermissionDeniedError) as exc:
            raise CommandError(str(exc)) from exc
        self.stdout.write(self.style.SUCCESS(f"Set up {business!r} on the {plan} plan."))
        self.stdout.write(f"The owner signs in with {email or phone} and the password given.")
        self.stdout.write(f"Owner membership: {member.id}")

    def _plan(self, plan, licence_file):
        document = None
        if licence_file and licence.mode() == "required":
            try:
                document = json.loads(Path(licence_file).read_text(encoding="utf-8"))
            except (OSError, ValueError) as exc:
                raise CommandError(f"Can't use {licence_file}: {exc}") from None
        return licensed_plan(plan, document, given=bool(licence_file))

    def _ask_password(self):
        first = getpass.getpass("Owner's password: ")
        if first != getpass.getpass("Type it again: "):
            raise CommandError("The passwords differ. Nothing was set up.")
        return first
