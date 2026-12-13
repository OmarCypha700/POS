"""The daily check-in with the control centre (ADR-057, ADR-058, step 8.4).

Outbound only. It sends this installation's health (contracts/control-centre/check-in.v1)
and nothing else: no sales, products, people or names. It gets the current licence back. If
the control centre can't be reached nothing changes: the licence in force stays, and the POS
never waits on this.
"""

import json
import logging
import urllib.error
import urllib.request
from datetime import datetime
from email.utils import parsedate_to_datetime
from pathlib import Path

from django.conf import settings
from django.utils import timezone

from apps.accounts.models import Device
from apps.organisations.models import Tenant
from apps.platform_core.context import platform_scope
from apps.subscriptions import licence

from . import backups

logger = logging.getLogger(__name__)
TIMEOUT_SECONDS = 15
BACKUP_LATE_HOURS = 48


class CheckInError(RuntimeError):
    pass


def _hours_since(moment):
    return round(max(0.0, (timezone.now() - moment).total_seconds()) / 3600, 1)


def hosted_backup_status():
    """The VPS's report (deploy/backup.py) for a hosted installation, or None."""
    path = getattr(settings, "BACKUP_STATUS_FILE", "")
    if not path:
        return None
    try:
        status = json.loads(Path(path).read_text(encoding="utf-8"))
    except (OSError, ValueError):
        return {}
    return status if isinstance(status, dict) else {}


def _moment(value):
    try:
        moment = datetime.fromisoformat(str(value).replace("Z", "+00:00"))
    except ValueError:
        return None
    return moment if moment.tzinfo else None


def backup_age_hours():
    """Hours since the newest backup: from the VPS's report where hosted (step 8.6), else
    from BACKUP_DIR (local servers). None where there is none."""
    status = hosted_backup_status()
    if status is not None:
        moment = _moment(status.get("last_backup_at"))
        return _hours_since(moment) if moment else None
    folder = getattr(settings, "BACKUP_DIR", "")
    if not folder or not Path(folder).is_dir():
        return None
    found = backups.backups(folder)
    if not found:
        return None
    return round((timezone.now().timestamp() - found[0].stat().st_mtime) / 3600, 1)


def drill_fields():
    """The last restore check, where the VPS reports one."""
    status = hosted_backup_status() or {}
    moment = _moment(status.get("last_drill_at"))
    if moment is None:
        return {}
    return {
        "drill_age_days": round(_hours_since(moment) / 24, 1),
        "drill_ok": bool(status.get("last_drill_ok")),
    }


def payload():
    """Exactly the fields the check-in contract allows."""
    age = backup_age_hours()
    with platform_scope():
        devices = Device.objects.filter(status=Device.Status.ACTIVE).count()
        businesses = Tenant.objects.count()
    drill = drill_fields()
    late = age is not None and age > BACKUP_LATE_HOURS
    return {
        **drill,
        "version": str(getattr(settings, "APP_VERSION", "dev")),
        "health": "degraded" if late or drill.get("drill_ok") is False else "ok",
        "backup_age_hours": age,
        "licence_state": licence.current().state,
        "devices": devices,
        "businesses": businesses,
    }


def _post(url, token, body):
    """(reply dict, Date header) from the control centre. Raises CheckInError."""
    request = urllib.request.Request(  # noqa: S310 - the URL is our own setting, https only
        url,
        data=json.dumps(body).encode(),
        headers={"Authorization": f"Bearer {token}", "Content-Type": "application/json"},
        method="POST",
    )
    try:
        with urllib.request.urlopen(request, timeout=TIMEOUT_SECONDS) as response:  # noqa: S310
            return json.loads(response.read(64 * 1024)), response.headers.get("Date")
    except urllib.error.HTTPError as exc:
        raise CheckInError(f"The control centre answered {exc.code}.") from None
    except (urllib.error.URLError, TimeoutError, OSError) as exc:
        raise CheckInError(f"The control centre could not be reached: {exc}.") from None
    except ValueError:
        raise CheckInError("The control centre's answer was not readable.") from None


def check_in():
    """Send the check-in and install the licence that comes back. Returns a short report."""
    base = getattr(settings, "CONTROL_CENTRE_URL", "").rstrip("/")
    token = getattr(settings, "CONTROL_CENTRE_TOKEN", "")
    if not base or not token:
        raise CheckInError("CONTROL_CENTRE_URL and CONTROL_CENTRE_TOKEN are not both set.")
    if not base.startswith("https://") and not settings.DEBUG:
        raise CheckInError("CONTROL_CENTRE_URL must start with https://.")
    reply, date = _post(f"{base}/api/check-in", token, payload())
    if date:
        try:
            licence.note_time(parsedate_to_datetime(date))
        except (TypeError, ValueError):
            logger.warning("check-in: unreadable Date header %r", date)
    document = reply.get("licence") if isinstance(reply, dict) else None
    if document is None:
        return "Checked in. The control centre has no licence for this installation."
    try:
        found, installed = licence.install(document, source="check_in")
    except licence.LicenceError as exc:
        # Keep the licence in force; a bad reply must never make things worse.
        logger.error("check-in: licence refused (%s): %s", exc.code, exc)
        raise CheckInError(f"The licence received was refused: {exc}") from None
    if installed:
        return f"Checked in. New licence installed: {found}."
    return f"Checked in. The licence in force is current: {found}."
