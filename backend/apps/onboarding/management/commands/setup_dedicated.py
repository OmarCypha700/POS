import json
import sys

from django.conf import settings
from django.core.management.base import BaseCommand, CommandError
from django.db import transaction

from apps.organisations import services as orgs
from apps.organisations.models import Organisation
from apps.platform_core.errors import DomainError, PermissionDeniedError
from apps.subscriptions.models import Plan

from ... import services
from .setup_local import licensed_plan

FIELDS = {"business", "owner", "email", "phone", "plan", "password", "licence", "business_type"}


class Command(BaseCommand):
    help = (
        "Create a dedicated installation's one business and its owner (step 8.5). Run by "
        "deploy/provision.py, which sends the details as JSON on standard input, so the "
        "owner's first password never appears on a command line. Running it again does "
        "nothing once the business exists."
    )

    def add_arguments(self, parser):
        parser.add_argument("source", help="'-' for standard input")

    def handle(self, source, **options):
        if settings.DEPLOYMENT_MODE != "dedicated":
            raise CommandError("Only for a dedicated installation (DEPLOYMENT_MODE=dedicated).")
        if source != "-":
            raise CommandError("Send the details on standard input ('-').")
        try:
            data = json.loads(sys.stdin.read())
        except ValueError:
            raise CommandError("Standard input is not JSON.") from None
        if not isinstance(data, dict) or set(data) - FIELDS:
            raise CommandError(f"Expected an object with only: {', '.join(sorted(FIELDS))}.")
        if orgs.tenant_count():
            self.stdout.write("Already set up: the business exists. Nothing changed.")
            return
        for name in ("business", "owner", "password"):
            if not isinstance(data.get(name), str) or not data[name].strip():
                raise CommandError(f"{name} is missing.")
        email, phone = data.get("email") or None, data.get("phone") or None
        if not (email or phone):
            raise CommandError("The owner needs an email or a phone number to sign in with.")
        business_type = data.get("business_type") or ""
        if business_type and business_type not in Organisation.BusinessType.values:
            raise CommandError(f"Unknown business type {business_type!r}.")
        with transaction.atomic():
            plan = licensed_plan(data.get("plan"), data.get("licence"), given=False)
            if not Plan.objects.filter(code=plan).exists():
                raise CommandError(f"Unknown plan {plan!r}.")
            try:
                services.setup_installation(
                    business_name=data["business"],
                    owner_name=data["owner"],
                    password=data["password"],
                    email=email,
                    phone=phone,
                    plan_code=plan,
                    business_type=business_type,
                )
            except (DomainError, PermissionDeniedError) as exc:
                raise CommandError(str(exc)) from exc
        self.stdout.write(f"Set up {data['business']!r} on the {plan} plan.")
        self.stdout.write(f"The owner signs in with {email or phone} and the first password.")
