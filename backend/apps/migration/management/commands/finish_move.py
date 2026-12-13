import uuid

from django.core.management.base import BaseCommand, CommandError

from apps.migration import arrival, package
from apps.migration.management import report_options


class Command(BaseCommand):
    help = (
        "Hand an imported business over, after the last delta: give the owner a first password "
        "(shown once), set the plan and open the business. No delta can be applied afterwards."
    )

    def add_arguments(self, parser):
        parser.add_argument("tenant_id", type=uuid.UUID)
        parser.add_argument("--owner", help="email or phone, if there are several owners")
        parser.add_argument("--plan", help="instead of the plan it ran on at the source")
        parser.add_argument("--dry-run", action="store_true", help="check it all, keep nothing")
        report_options.add_arguments(parser)

    def handle(self, *args, tenant_id, owner, plan, dry_run, **options):
        report_options.check(options["report"])
        explained = report_options.explanations(options["explanations"])
        try:
            done = arrival.finish_move(
                tenant_id, owner=owner, plan=plan, dry_run=dry_run, explanations=explained
            )
        except package.PackageError as exc:
            raise CommandError("; ".join(exc.problems)) from exc
        self.stdout.write(f"Business: {done['business']} ({done['tenant_id']})")
        self.stdout.write(f"Plan: {done['plan']}. Status: {done['status']}.")
        held = ", ".join(f"{n} {s}" for s, n in sorted(done["held"].items())) or "none"
        self.stdout.write(f"Sales and other records sent during the move: {held}.")
        if done["browser_devices_retired"]:
            self.stdout.write(
                f"Browser tills retired: {done['browser_devices_retired']}. Each registers "
                "again when it signs in here; desktop tills carry on."
            )
        for refused in done["held_refused"]:
            self.stdout.write(
                f"  Refused: {refused['event_type']} ({refused['error_code']}). It is listed "
                "under Needs attention."
            )
        for problem in done["needs_explaining"]:
            self.stdout.write(f"  Needs explaining before the move can finish: {problem}")
        if dry_run:
            self.stdout.write(f"Dry run: {done['owner']} would get a first password.")
            return
        self.stdout.write(f"The owner signs in with: {done['owner']}")
        self.stdout.write(f"First password (shown only now): {done['password']}")
        self.stdout.write(
            "They must change it when they sign in, then set new passwords for their staff."
        )
        # Last: the password above is shown only now, whatever happens to the file.
        report_options.write(self, done["report"], options["report"])
