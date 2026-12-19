from django.core.management.base import BaseCommand

from apps.organisations.models import Tenant
from apps.platform_core.context import tenant_context

from ... import services


class Command(BaseCommand):
    help = "Give every product and variant without a SKU one made from its names."

    def handle(self, *args, **options):
        for tenant in Tenant.objects.order_by("name"):
            with tenant_context(tenant.pk):
                filled = services.fill_missing_skus()
            self.stdout.write(f"{tenant.name}: {len(filled)} SKU(s) filled in.")
            for label, sku in filled:
                self.stdout.write(f"  {label}: {sku}")
