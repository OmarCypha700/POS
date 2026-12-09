"""Check in with the control centre: send this installation's health, get its licence.
Run daily (local servers: a scheduled task; hosted: provisioning sets it up). A failure
changes nothing and is safe to retry."""

from django.core.management.base import BaseCommand, CommandError

from ... import check_in


class Command(BaseCommand):
    help = "Send this installation's health to the control centre and fetch its licence."

    def handle(self, *args, **options):
        try:
            self.stdout.write(check_in.check_in())
        except check_in.CheckInError as exc:
            raise CommandError(str(exc)) from None
