import uuid

from django.core.management.base import BaseCommand, CommandError
from django.db import transaction

from apps.organisations import modules
from apps.organisations import services as organisations
from apps.organisations.models import Tenant
from apps.platform_core.context import tenant_context
from apps.platform_core.errors import DomainError
from apps.reporting import services as reporting
from apps.subscriptions import services as subscriptions


class Command(BaseCommand):
    help = (
        "Change a business's plan, up or down. Nothing is deleted: going down only stops "
        "new additions over the new limits. --dry-run shows what would change."
    )

    def add_arguments(self, parser):
        parser.add_argument("tenant_id", type=uuid.UUID)
        parser.add_argument("plan", help="the plan's code, for example free_mobile or business")
        parser.add_argument("--asked-by", required=True, help="who at the business asked")
        parser.add_argument("--staff", required=True, help="the Alfa Calix staff member")
        parser.add_argument("--dry-run", action="store_true", help="check it all, keep nothing")

    def handle(self, *args, tenant_id, plan, asked_by, staff, dry_run, **options):
        tenant = Tenant.objects.filter(pk=tenant_id).first()
        if tenant is None:
            raise CommandError("There is no such business here.")
        with tenant_context(tenant_id), transaction.atomic():
            was = subscriptions.entitlements()
            had = _features_on()
            try:
                before, after = organisations.change_plan(
                    tenant_id, plan, asked_by=asked_by, staff=staff
                )
            except DomainError as exc:
                raise CommandError(exc.detail) from exc
            now = subscriptions.entitlements()
            used = reporting.usage_counts()
            has = _features_on()
            organisation = organisations.primary_organisation()
            own = subscriptions.current_subscription().overrides
            chose_shifts = organisation is not None and organisation.use_shifts is not None
            if dry_run:
                transaction.set_rollback(True)

        self.stdout.write(f"{tenant.name}: {before} to {after}.")
        for key, count in used.items():
            old, new = was.get(key, 0), now.get(key, 0)
            line = f"  {key}: {count} used, limit {_limit(old)} to {_limit(new)}"
            if new is not None and count > new:
                line += f" ({count - new} over: all are kept, no more can be added)"
            self.stdout.write(line)
        for key in sorted({*was, *now}):
            if key.startswith("features.") and bool(was.get(key)) != bool(now.get(key)):
                self.stdout.write(f"  {key}: {'now on' if now.get(key) else 'now off'}")
        key = "defaults.shifts_on"
        if not chose_shifts and bool(was.get(key)) != bool(now.get(key)):
            state = "start" if now.get(key) else "stop"
            self.stdout.write(f"  Tills will {state} using shifts: the owner has not chosen.")
        for name in sorted(had - has):
            self.stdout.write(f"  {name} will be hidden. Its records are kept.")
        for name in sorted(has - had):
            self.stdout.write(f"  {name} will appear.")
        if own:
            self.stdout.write(f"  Special values for this business still apply: {own}")
        if dry_run:
            self.stdout.write("Dry run: nothing changed.")
        else:
            self.stdout.write(
                "Changed. Open tills pick it up within five minutes, or at once with Sync now."
            )


def _features_on():
    """The names of the modules in force (doc 27). Shifts have their own line."""
    return {
        state.module.name for key, state in modules.states().items() if state.on and key != "shifts"
    }


def _limit(value):
    return "none" if value is None else value
