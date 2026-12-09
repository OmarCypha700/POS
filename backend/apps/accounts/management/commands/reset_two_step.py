"""python localserver.py manage reset_two_step <email or phone>: turn off someone's two-step
sign-in from the server PC (step 5.5, D-P11), for the last owner who lost both the phone and
the recovery codes. Whoever can run this on the server PC already controls the data. Recorded
in the audit log of every business the person belongs to."""

from django.core.management.base import BaseCommand, CommandError

from apps.accounts import services, two_step


class Command(BaseCommand):
    help = "Turn off two-step sign-in for one account (lost phone and recovery codes)."

    def add_arguments(self, parser):
        parser.add_argument("account", help="The account's email address or phone number")

    def handle(self, *args, **options):
        user = services.find_user(options["account"])
        if user is None:
            raise CommandError("No account with that email address or phone number.")
        if not two_step.is_enabled(user):
            self.stdout.write("Two-step sign-in is not on for this account; nothing to do.")
            return
        businesses = two_step.reset_on_server(user)
        self.stdout.write(
            f"Two-step sign-in is off for {user.display_name}. They can sign in with the "
            f"password and set it up again ({businesses} business(es) recorded it in the "
            "audit log)."
        )
