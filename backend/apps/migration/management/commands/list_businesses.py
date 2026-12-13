from django.core.management.base import BaseCommand

from apps.organisations.models import Tenant


class Command(BaseCommand):
    help = "The businesses on this installation, with the id the move commands take."

    def handle(self, *args, **options):
        for tenant in Tenant.objects.order_by("name"):
            moved = f", moved to {tenant.moved_to}" if tenant.moved_to else ""
            self.stdout.write(f"{tenant.pk}  {tenant.name}  ({tenant.status}{moved})")
