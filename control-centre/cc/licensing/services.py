"""Issuing licences and taking check-ins (ADR-057, ADR-058).

Installations only ever call out: they check in once a day with their health and get their
current licence back. A licence is renewed while the installation is active; a suspended or
leaving installation keeps its last licence until it runs out (then the POS's grace period
starts; selling never stops).
"""

import hashlib
import json
import secrets
import uuid
from datetime import timedelta
from functools import lru_cache
from pathlib import Path

import jsonschema
from django.conf import settings
from django.db import transaction
from django.utils import timezone

from cc.core import signing
from cc.core.network import client_ip
from cc.registry.models import Installation
from cc.stafflog.services import record

from .models import CheckIn, CheckInToken, Licence, PlanTerms

VALID_DAYS = 45
REFRESH_HOURS = 24
LICENSED = (Installation.Deployment.LOCAL, Installation.Deployment.DEDICATED)
# Hosted by us: backed up and restore-checked by deploy/backup.py (steps 8.6, ADR-060).
HOSTED = (Installation.Deployment.DEDICATED, Installation.Deployment.SHARED)
TOKEN_PREFIX = "cci_"  # noqa: S105 - a marker, not a secret


class LicenceError(ValueError):
    pass


@lru_cache(maxsize=4)
def schema(name):
    path = Path(settings.CONTRACTS_DIR) / "control-centre" / name
    return json.loads(path.read_text(encoding="utf-8"))


def _iso(moment):
    return moment.isoformat().replace("+00:00", "Z")


def _token_hash(token):
    return hashlib.sha256(token.encode()).hexdigest()


def issue(installation, *, by, request=None):
    """Sign and keep a new licence for `installation`."""
    if installation.deployment not in LICENSED:
        raise LicenceError(f"{installation} is {installation.deployment}: it reads plans directly.")
    # Planned ones too: provisioning installs the first licence before the shop opens.
    if installation.state not in (Installation.State.PLANNED, Installation.State.ACTIVE):
        raise LicenceError(
            f"{installation} is {installation.state}: only planned or active ones get licences."
        )
    terms = PlanTerms.objects.filter(plan=installation.plan).first()
    if terms is None:
        raise LicenceError(f"No terms are set for the {installation.plan} plan.")
    now = timezone.now().replace(microsecond=0)
    body = {
        "licence_id": str(uuid.uuid4()),
        "installation_id": str(installation.installation_id),
        "deployment": installation.deployment,
        "plan": installation.plan,
        "entitlements": terms.entitlements,
        "issued_at": _iso(now),
        "valid_until": _iso(now + timedelta(days=VALID_DAYS)),
        "refresh_after": _iso(now + timedelta(hours=REFRESH_HOURS)),
    }
    jsonschema.validate(body, schema("licence.v1.schema.json")["$defs"]["body"])
    document = signing.sign(body)
    licence = Licence.objects.create(
        installation=installation,
        licence_id=body["licence_id"],
        kid=document["kid"],
        plan=installation.plan,
        issued_at=now,
        valid_until=now + timedelta(days=VALID_DAYS),
        refresh_after=now + timedelta(hours=REFRESH_HOURS),
        document=document,
        issued_by=getattr(by, "get_username", lambda: str(by))(),
    )
    if by != "check-in":
        record(
            by,
            "licence.issued",
            obj=installation,
            reason=f"until {body['valid_until']}",
            request=request,
        )
    return licence


def current_licence(installation):
    """The licence to hand back at check-in: renewed when due and the installation is active,
    else the latest one (which may have run out: the POS deals with that)."""
    latest = installation.licences.order_by("-issued_at").first()
    due = latest is None or timezone.now() >= latest.refresh_after
    if (
        due
        and installation.state == Installation.State.ACTIVE
        and installation.deployment in LICENSED
    ):
        try:
            return issue(installation, by="check-in")
        except LicenceError:
            return latest
    return latest


def new_token(installation, *, by):
    """A new check-in token (the old one stops working). Returned once; only its hash is kept."""
    token = TOKEN_PREFIX + secrets.token_urlsafe(32)
    CheckInToken.objects.update_or_create(
        installation=installation, defaults={"token_hash": _token_hash(token)}
    )
    record(by, "installation.token_replaced", obj=installation)
    return token


def installation_for(token):
    if not token or not token.startswith(TOKEN_PREFIX):
        return None
    found = (
        CheckInToken.objects.select_related("installation")
        .filter(token_hash=_token_hash(token))
        .first()
    )
    if found is None or found.installation.state == Installation.State.REMOVED:
        return None
    return found.installation


@transaction.atomic
def check_in(installation, payload, *, request=None):
    """Record the check-in (only the allowed fields) and return the reply."""
    jsonschema.validate(payload, schema("check-in.v1.schema.json"))
    CheckIn.objects.create(
        installation=installation,
        ip=client_ip(request) if request is not None else "",
        **payload,
    )
    licence = current_licence(installation)
    return {
        "licence": licence.document if licence is not None else None,
        "server_time": _iso(timezone.now().replace(microsecond=0)),
    }


# ---- What needs attention (step 8.6) ----------------------------------------------------

LATE_HOURS = 26  # a nightly backup or check-in older than this is late (ADR-056)
DRILL_LATE_DAYS = 92  # every hosted customer is restore-checked at least once a quarter


def attention(now=None):
    """[(installation, problem)] for every running installation that needs a person: no
    check-in, a late backup, or a restore check that failed or is overdue."""
    now = now or timezone.now()
    problems = []
    running = Installation.objects.filter(
        state__in=[Installation.State.ACTIVE, Installation.State.SUSPENDED]
    ).order_by("slug")
    for installation in running:
        last = installation.check_ins.order_by("-received_at").first()
        if last is None:
            problems.append((installation, "has never checked in"))
            continue
        hours = (now - last.received_at).total_seconds() / 3600
        if hours > LATE_HOURS:
            problems.append((installation, f"last checked in {hours:.0f} hours ago"))
        if last.backup_age_hours is None:
            if installation.deployment in (*LICENSED, *HOSTED):
                problems.append((installation, "reports no backup"))
        elif last.backup_age_hours > LATE_HOURS:
            problems.append(
                (installation, f"newest backup is {last.backup_age_hours:.0f} hours old")
            )
        if installation.deployment in HOSTED:
            if last.drill_ok is False:
                problems.append((installation, "its last restore check failed"))
            elif last.drill_age_days is None or last.drill_age_days > DRILL_LATE_DAYS:
                problems.append((installation, "no restore check in the last quarter"))
    return problems
