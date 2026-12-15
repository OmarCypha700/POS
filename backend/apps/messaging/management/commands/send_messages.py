import time

from django.core.management.base import BaseCommand

from apps.messaging import services


class Command(BaseCommand):
    help = (
        "Send the emails and SMS waiting in the outbox (Brevo). Run it every minute from a "
        "scheduler, or with --every 60 to keep it running."
    )

    def add_arguments(self, parser):
        parser.add_argument(
            "--every", type=int, default=0, help="stay running, looking every N seconds"
        )

    def handle(self, *args, **options):
        while True:
            done = services.deliver_due()
            if done["sent"] or done["failed"] or done["waiting"]:
                self.stdout.write(
                    f"sent {done['sent']}, failed {done['failed']}, will retry {done['waiting']}"
                )
            if not options["every"]:
                return
            time.sleep(options["every"])
