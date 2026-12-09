"""Add a staff member, on the control centre's server. Asks for the password (never as an
argument, so it stays out of shell history), shows the authenticator set-up key once, and
activates the account only after a code from the phone is entered."""

import getpass

from django.core.exceptions import ValidationError
from django.core.management.base import BaseCommand, CommandError

from cc.core import totp
from cc.staff import services


class Command(BaseCommand):
    help = "Add a staff member with a required authenticator-app code."

    def add_arguments(self, parser):
        parser.add_argument("username")
        parser.add_argument("--email", required=True)
        parser.add_argument("--role", required=True, choices=[*services.ROLES, services.ADMIN_ROLE])

    def handle(self, username, email, role, **options):
        password = getpass.getpass("Password: ")
        if password != getpass.getpass("Password again: "):
            raise CommandError("The passwords don't match. Nothing was added.")
        by = f"server:{getpass.getuser()}"
        try:
            user, secret = services.create_staff(username, email, password, role, by=by)
        except (services.StaffError, ValidationError) as exc:
            raise CommandError(" ".join(getattr(exc, "messages", [str(exc)]))) from None
        show_and_confirm(self, user, secret, by)


def show_and_confirm(command, user, secret, by):
    command.stdout.write(
        "\nIn the authenticator app, add an account and type this key (shown once):\n\n"
        f"    {totp.grouped(secret)}\n\n"
        f"Or import: {totp.setup_uri(secret, user.get_username())}\n"
    )
    for _ in range(3):
        code = input("Code the app shows now: ")
        if services.confirm_code(user, code, by=by):
            command.stdout.write(command.style.SUCCESS(f"{user} can now sign in."))
            return
        command.stdout.write("That code doesn't match. Check the phone's clock and try again.")
    raise CommandError(
        f"Not confirmed: {user} can't sign in yet. Run reset_staff_code {user} to try again."
    )
