import uuid

from django.core.management.base import BaseCommand, CommandError

from apps.migration import report
from apps.migration.management import report_options
from apps.platform_core.context import tenant_context


class Command(BaseCommand):
    help = "Write a business's newest reconciliation report again, as a file and a page."

    def add_arguments(self, parser):
        parser.add_argument("tenant_id", type=uuid.UUID)
        parser.add_argument("report", metavar="FILE.json")

    def handle(self, *args, tenant_id, **options):
        report_options.check(options["report"])
        with tenant_context(tenant_id):
            data = report.latest()
        if data is None:
            raise CommandError("There is no move report for this business here.")
        report_options.write(self, data, options["report"])
