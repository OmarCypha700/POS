"""Signed offline licences (ADR-057, doc 24 §5.8).

A local server or dedicated installation runs on the plan its licence carries. The licence is
checked here, offline, with the control centre's public keys that ship with the app
(licence_keys.py). It is fetched daily by check-in or installed from a file.

**A licence never stops a sale** (D8-8). Its states:
- `valid` until `valid_until`;
- `grace` for 30 days after that: everything works, owners and managers see a notice;
- `admin_paused` after grace: no new staff, branches or tills. Selling, refunds, shifts,
  reports and exports carry on, so a business can always take its data away;
- `missing` when none is installed: as `admin_paused`;
- `off` where licences don't apply (shared cloud, development, or no keys shipped yet).

Time is the latest of this computer's clock, the newest licence's issue time and the control
centre's clock at the last check-in, and that latest time is stored: setting the clock back
can't bring an expired licence back.
"""

import base64
import binascii
import json
from dataclasses import dataclass
from datetime import datetime, timedelta
from functools import lru_cache
from pathlib import Path

import jsonschema
from cryptography.exceptions import InvalidSignature
from cryptography.hazmat.primitives.asymmetric.ed25519 import Ed25519PublicKey
from django.conf import settings
from django.db import transaction
from django.utils import timezone
from rest_framework import status

from apps.platform_core.errors import DomainError

from .models import InstalledLicence, LicenceClock

GRACE_DAYS = 30
# Adding these is an "admin change" that pauses after grace. Devices are not among them: a
# replacement phone for a cashier must always be possible, or selling could stop.
ADMIN_LIMITS = frozenset({"limits.branches", "limits.registers", "limits.staff"})
# Store the latest time seen at most this often, so reads don't write on every request.
_CLOCK_STEP = timedelta(minutes=5)


class LicenceError(ValueError):
    """A licence that can't be accepted. `code` says why, for logs and the command line."""

    def __init__(self, code, detail):
        super().__init__(detail)
        self.code = code


class LicencePaused(DomainError):
    status_code = status.HTTP_403_FORBIDDEN
    code = "licence_admin_paused"
    title = "Paused until the licence is renewed"


@dataclass(frozen=True)
class LicenceState:
    state: str
    plan: str | None = None
    entitlements: dict | None = None
    valid_until: datetime | None = None
    grace_until: datetime | None = None

    @property
    def admin_allowed(self):
        return self.state in ("valid", "grace", "off")

    def as_json(self):
        return {
            "state": self.state,
            "plan": self.plan,
            "valid_until": self.valid_until.isoformat() if self.valid_until else None,
            "grace_until": self.grace_until.isoformat() if self.grace_until else None,
        }


def mode():
    return getattr(settings, "LICENCE_MODE", "off")


@lru_cache(maxsize=4)
def _schema(directory):
    path = Path(directory) / "control-centre" / "licence.v1.schema.json"
    return json.loads(path.read_text(encoding="utf-8"))


def _b64url(text):
    return base64.urlsafe_b64decode(text + "=" * (-len(text) % 4))


def _when(text):
    return datetime.fromisoformat(text.replace("Z", "+00:00"))


def verify(document):
    """The licence body, if `document` is a genuine licence for this installation. Raises
    LicenceError otherwise. Nothing is stored."""
    schema = _schema(settings.CONTRACTS_DIR)
    try:
        jsonschema.validate(document, schema)
    except jsonschema.ValidationError:
        raise LicenceError("malformed", "This is not a licence file.") from None
    encoded_key = getattr(settings, "LICENCE_PUBLIC_KEYS", {}).get(document["kid"])
    if encoded_key is None:
        raise LicenceError("unknown_key", f"Signed with key {document['kid']}, unknown here.")
    try:
        data = _b64url(document["body"])
        public = Ed25519PublicKey.from_public_bytes(base64.b64decode(encoded_key))
        public.verify(_b64url(document["sig"]), data)
    except (InvalidSignature, binascii.Error, ValueError):
        raise LicenceError("bad_signature", "The licence was changed or is not genuine.") from None
    try:
        body = json.loads(data)
        jsonschema.validate(body, schema["$defs"]["body"])
    except (ValueError, jsonschema.ValidationError):
        raise LicenceError("malformed", "The licence's contents are not readable.") from None
    if body["installation_id"] != str(settings.INSTALLATION_ID):
        raise LicenceError("other_installation", "This licence is for another installation.")
    if body["deployment"] != settings.DEPLOYMENT_MODE:
        raise LicenceError(
            "other_deployment", f"This licence is for a {body['deployment']} installation."
        )
    return body


def note_time(moment):
    """Move the latest time seen forward to `moment` (never back)."""
    with transaction.atomic():
        clock, created = LicenceClock.objects.select_for_update().get_or_create(
            singleton=True, defaults={"latest_seen": moment}
        )
        if not created and moment > clock.latest_seen:
            clock.latest_seen = moment
            clock.save(update_fields=["latest_seen"])


def effective_now():
    """The latest of this computer's clock and every time seen before."""
    now = timezone.now()
    clock = LicenceClock.objects.filter(singleton=True).first()
    if clock is None or now > clock.latest_seen + _CLOCK_STEP:
        note_time(now)
    return max(now, clock.latest_seen) if clock is not None else now


def install(document, *, source):
    """Check `document` and keep it if it is newer than the one in force. Returns
    (licence, installed: bool). Raises LicenceError if it isn't genuine."""
    body = verify(document)
    issued_at = _when(body["issued_at"])
    current = InstalledLicence.objects.order_by("-issued_at").first()
    note_time(issued_at)
    if current is not None and issued_at <= current.issued_at:
        return current, False
    licence = InstalledLicence.objects.create(
        licence_id=body["licence_id"],
        kid=document["kid"],
        plan=body["plan"],
        entitlements=body["entitlements"],
        issued_at=issued_at,
        valid_until=_when(body["valid_until"]),
        refresh_after=_when(body["refresh_after"]),
        document=document,
        source=source,
    )
    return licence, True


def current():
    """The licence state now."""
    if mode() != "required":
        return LicenceState("off")
    licence = InstalledLicence.objects.order_by("-issued_at").first()
    if licence is None:
        return LicenceState("missing")
    now = effective_now()
    grace_until = licence.valid_until + timedelta(days=GRACE_DAYS)
    if now < licence.valid_until:
        state = "valid"
    elif now < grace_until:
        state = "grace"
    else:
        state = "admin_paused"
    return LicenceState(state, licence.plan, licence.entitlements, licence.valid_until, grace_until)


def require_admin_allowed():
    """Raise LicencePaused when admin changes are paused (never called on a sale)."""
    found = current()
    if not found.admin_allowed:
        detail = (
            "No licence is installed, so adding staff, branches and tills is paused. "
            if found.state == "missing"
            else "The licence ran out, so adding staff, branches and tills is paused. "
        )
        raise LicencePaused(
            detail + "Selling and everything else works as normal.",
            extra={"licence_state": found.state},
        )


def me_section(membership, device):
    """The /me section the app caches: the licence state, or None where licences are off."""
    found = current()
    return None if found.state == "off" else found.as_json()
