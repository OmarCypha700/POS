from django.core.management.base import BaseCommand

from apps.organisations.models import Tenant
from apps.platform_core.context import tenant_context

from ... import services


class Command(BaseCommand):
    help = "Report batch quantities that need attention. Changes nothing."

    def handle(self, *args, **options):
        for tenant in Tenant.objects.order_by("name"):
            with tenant_context(tenant.pk):
                problems = services.batch_problems()
            self.stdout.write(f"{tenant.name}: {len(problems)} problem(s).")
            for problem in problems:
                self.stdout.write(f"  {problem}")
