"""Give a staff member a new authenticator secret (lost or new phone). The old one stops
working at once; the account can't sign in until the new code is confirmed."""

import getpass

from django.contrib.auth import get_user_model
from django.core.management.base import BaseCommand, CommandError

from cc.staff import services

from .add_staff import show_and_confirm


class Command(BaseCommand):
    help = "Replace a staff member's authenticator-app secret."

    def add_arguments(self, parser):
        parser.add_argument("username")

    def handle(self, username, **options):
        user = get_user_model().objects.filter(username__iexact=username).first()
        if user is None:
            raise CommandError(f"No staff member called {username}.")
        by = f"server:{getpass.getuser()}"
        secret = services.new_code(user, by=by)
        show_and_confirm(self, user, secret, by)
