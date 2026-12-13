"""Check every payment still waiting with its provider (doc 21 D6-6): run it every few minutes
from the server's scheduler (Windows Task Scheduler on a local server, cron when hosted).

The till already checks the payment it is waiting for; this catches the rest, such as a
payment the customer approved after the cashier stopped waiting, and expires attempts after
24 hours. Since step 6.4 it also sends approved refunds the provider has not accepted yet (for
example while it could not be reached) and asks about refunds still being processed. Safe to
run as often as you like: a repeated check changes nothing, and a refund is sent with its own
reference, so it is never refunded twice.
"""

from django.core.management.base import BaseCommand

from apps.organisations.models import Tenant
from apps.payments import services
from apps.payments.models import PaymentAttempt, ProviderRefund
from apps.platform_core.context import platform_scope, tenant_context


class Command(BaseCommand):
    help = (
        "Check waiting provider payments with the provider; expire those over 24 hours; send "
        "and check refunds through the provider."
    )

    def handle(self, *args, **options):
        # Which businesses have something waiting: platform code, across businesses.
        with platform_scope():
            tenant_ids = set(
                PaymentAttempt.all_tenants.filter(status__in=services.CHECKED).values_list(
                    "tenant_id", flat=True
                )
            ) | set(
                ProviderRefund.all_tenants.filter(status__in=services.REFUND_OPEN).values_list(
                    "tenant_id", flat=True
                )
            )
        totals, refunds = {}, {}
        # A business frozen for a move is read-only; its new server asks about these.
        for tenant in Tenant.objects.filter(pk__in=list(tenant_ids)).exclude(
            status=Tenant.Status.WRITE_FROZEN
        ):
            with tenant_context(tenant.pk):
                for state, count in services.check_due().items():
                    totals[state] = totals.get(state, 0) + count
                for state, count in services.refunds_due().items():
                    refunds[state] = refunds.get(state, 0) + count
        summary = ", ".join(f"{n} {s}" for s, n in sorted(totals.items())) or "nothing waiting"
        self.stdout.write(f"Checked payments: {summary}.")
        if refunds:
            done = ", ".join(f"{n} {s}" for s, n in sorted(refunds.items()))
            self.stdout.write(f"Refunds: {done}.")
