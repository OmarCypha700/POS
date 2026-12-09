import shutil
import sys
from pathlib import Path

from django.conf import settings
from django.core.management.base import BaseCommand
from django.db import connection
from django.utils import timezone

from apps.onboarding import local_tls, windows
from apps.organisations.models import Tenant
from apps.platform_core.context import tenant_context
from apps.subscriptions import licence
from apps.subscriptions.models import TenantSubscription

from ... import backups

BACKUP_OVERDUE_HOURS = 26  # doc 07 §8: alert when the last backup is older


class Command(BaseCommand):
    help = "Show the local server's state: database, business, plan, app, HTTPS and backups."

    def handle(self, *args, **options):
        ok = True
        with connection.cursor() as cursor:
            cursor.execute("SHOW server_version")
            self.stdout.write(
                f"Database:  PostgreSQL {cursor.fetchone()[0]}, {connection.settings_dict['NAME']}"
            )
        self.stdout.write(f"Mode:      {settings.DEPLOYMENT_MODE}")
        tenants = list(Tenant.objects.order_by("created_at"))
        if not tenants:
            ok = False
            self.stdout.write(self.style.WARNING("Business:  none yet (run setup)"))
        for tenant in tenants:
            with tenant_context(tenant.id):
                plan = TenantSubscription.objects.select_related("plan").first()
            in_force = licence.current().plan or (plan.plan.code if plan else "-")
            self.stdout.write(f"Business:  {tenant.name} (plan: {in_force})")
        found = licence.current()
        if found.state != "off":
            line = f"Licence:   {found.state}"
            if found.valid_until:
                line += f", valid until {found.valid_until:%Y-%m-%d}"
            if not found.admin_allowed:
                line += " (adding staff, branches and tills is paused)"
            ok &= found.state == "valid"
            self.stdout.write(self.style.WARNING(line) if found.state != "valid" else line)
        dist = Path(getattr(settings, "FRONTEND_DIST", ""))
        has_app = (dist / "index.html").is_file()
        ok &= has_app
        self.stdout.write(f"App:       {'built' if has_app else 'NOT BUILT'} ({dist})")

        tls = getattr(settings, "LOCAL_TLS_DIR", None)
        info = local_tls.read_info(tls) if tls else None
        if info is None:
            ok = False
            self.stdout.write(self.style.WARNING("HTTPS:     not set up (run certificates)"))
        else:
            where = ", ".join([*info["names"], *info["ips"]])
            line = f"HTTPS:     {where}; certificate until {info['server_expires']}"
            if info["renew_due"]:
                ok = False
                line += " RENEW NOW (run certificates)"
            self.stdout.write(self.style.WARNING(line) if info["renew_due"] else line)

        if sys.platform == "win32":
            states = windows.task_states()
            if not any(states.values()):
                self.stdout.write("Tasks:     not installed (run `install` as administrator)")
            else:
                line = ", ".join(f"{n} {s or 'MISSING'}" for n, s in states.items())
                down = [n for n in windows.SERVICE_TASKS if states.get(n) != "Running"]
                ok &= not down and all(states.values())
                self.stdout.write(
                    self.style.WARNING(f"Tasks:     {line}") if down else f"Tasks:     {line}"
                )

        folder = Path(getattr(settings, "BACKUP_DIR", ""))
        found = backups.backups(folder) if folder.is_dir() else []
        if found:
            newest = found[0]
            age = timezone.now().timestamp() - newest.stat().st_mtime
            hours = age / 3600
            late = hours > BACKUP_OVERDUE_HOURS
            ok &= not late
            line = f"Backups:   {len(found)} in {folder}; newest {hours:.1f} h ago ({newest.name})"
            self.stdout.write(self.style.WARNING(line + " OVERDUE") if late else line)
            free = shutil.disk_usage(folder).free / 1024**3
            self.stdout.write(f"           {free:.1f} GB free on the backup drive")
        else:
            ok = False
            self.stdout.write(self.style.WARNING(f"Backups:   NONE in {folder}"))
        self.stdout.write(
            self.style.SUCCESS("All good.") if ok else self.style.WARNING("Needs attention.")
        )
