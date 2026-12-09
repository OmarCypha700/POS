from django.conf import settings
from django.core.management.base import BaseCommand, CommandError

from apps.organisations.models import Tenant

from ... import local_tls


class Command(BaseCommand):
    help = (
        "Make the local server's HTTPS certificates (step 4B.2): the shop's own certificate "
        "authority (once) and a server certificate for the addresses tills use, plus the "
        "Caddyfile for the HTTPS front. Run again to renew or to add an address."
    )

    def add_arguments(self, parser):
        parser.add_argument("--name", action="append", default=[], help="e.g. pos.local")
        parser.add_argument("--ip", action="append", default=[], help="e.g. 192.168.1.10")
        parser.add_argument(
            "--new-authority",
            action="store_true",
            help="Replace the shop's authority: every till must then install it again",
        )
        parser.add_argument("--app-port", type=int, default=8000)

    def handle(self, *args, name, ip, new_authority, app_port, **options):
        tenant = Tenant.objects.order_by("created_at").first()
        shop = tenant.name if tenant else "Shop"
        folder = settings.LOCAL_TLS_DIR
        try:
            info = local_tls.set_up(
                folder,
                shop_name=shop,
                names=name,
                ips=ip,
                new_authority=new_authority,
                app_port=app_port,
                log_dir=getattr(settings, "LOCAL_LOG_DIR", None),
            )
        except (local_tls.TlsError, ValueError) as exc:
            raise CommandError(str(exc)) from exc
        if info["made_authority"]:
            self.stdout.write(self.style.WARNING("Made a NEW certificate authority for this shop."))
            self.stdout.write(
                "Every till must install it once: open the /connect/ page on the till."
            )
        self.stdout.write(
            self.style.SUCCESS(f"Server certificate valid until {info['server_expires']}.")
        )
        self.stdout.write(f"Addresses: {', '.join([*info['names'], *info['ips']])}")
        self.stdout.write(f"Authority fingerprint (SHA-256): {info['authority_fingerprint']}")
        self.stdout.write(f"Caddyfile: {folder / local_tls.CADDYFILE}")
        self.stdout.write("Restart the server and the HTTPS front to use them.")
