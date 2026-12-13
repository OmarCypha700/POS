"""Events held after the last delta (step 9.3).

The old server goes on holding whatever a till sends, however late: a browser till that was
offline on the evening of the move still has its sales at the old address. They are carried
across in a small file and applied once the move is finished. Safe to repeat: an event is
known by its idempotency key, so one that already arrived is left alone.
"""

import hashlib
import json

from django.db import transaction
from django.utils import timezone

from apps.accounts.models import Device, Membership
from apps.audit import services as audit
from apps.platform_core.context import tenant_context
from apps.sync import services as sync
from apps.sync.models import HeldEvent

from . import package
from .entities import BY_NAME
from .models import Arrival
from .package import PackageError

FORMAT = "acpos-held"
ENTITY = BY_NAME["sync.held_event"]


def _checksum(events):
    return hashlib.sha256(json.dumps(events, sort_keys=True).encode()).hexdigest()


def export_held(tenant_id, out):
    """Write every event held for this business and not applied here to the text file `out`.
    Returns how many."""
    with tenant_context(tenant_id), transaction.atomic():
        events = [
            package.to_record(ENTITY, held)
            for held in HeldEvent.objects.filter(applied_at__isnull=True).order_by(
                "received_at", "device_seq"
            )
        ]
    document = {
        "format": FORMAT,
        "tenant_id": str(tenant_id),
        "exported_at": timezone.now().isoformat(),
        "sha256": _checksum(events),
        "events": events,
    }
    json.dump(document, out)
    return len(events)


def _read(source):
    try:
        document = json.load(source)
        ok = document["format"] == FORMAT and document["sha256"] == _checksum(document["events"])
    except (ValueError, KeyError, TypeError) as exc:
        raise PackageError("This is not a held-events file.") from exc
    if not ok:
        raise PackageError("The held-events file is damaged or not one.")
    return document


def _add(tenant_id, records):
    """Keep the events not already here. Returns the keys from unknown tills or people."""
    devices = {str(i) for i in Device.objects.values_list("id", flat=True)}
    people = {str(i) for i in Membership.objects.values_list("id", flat=True)}
    unknown = []
    for record in records:
        key = record["idempotency_key"]
        if HeldEvent.objects.filter(idempotency_key=key).exists():
            continue
        if record["device_id"] not in devices or record["membership_id"] not in people:
            unknown.append(key)
            continue
        values = package._instance_kwargs(ENTITY, record)
        if str(values["tenant_id"]) != str(tenant_id):
            raise PackageError("The file holds another business's events.")
        values["applied_at"], values["outcome"] = None, ""
        HeldEvent.objects.create(**values)
    return unknown


def apply_held_file(source, *, dry_run=False):
    """Apply a held-events file to a business that has finished moving here. Returns a
    summary; an event from a till or person this server doesn't know is listed, not
    applied."""
    document = _read(source)
    tenant_id = document["tenant_id"]
    with tenant_context(tenant_id), transaction.atomic():
        arrival = Arrival.objects.select_for_update().filter(tenant_id=tenant_id).first()
        if arrival is None or arrival.finished_at is None:
            # Before that, a delta carries them; applying them now would stop the delta.
            raise PackageError("Finish the move first (finish_move), then apply late events.")
        # The events keep their own times; what applying them writes is timed now.
        with package._keep_timestamps():
            unknown = _add(tenant_id, document["events"])
        held, refused = sync.apply_held()
        if held:
            audit.record(
                action="business.held_applied",
                target_type="tenant",
                target_id=tenant_id,
                after={"held_events": held},
            )
        if dry_run:
            transaction.set_rollback(True)
    return {"tenant_id": tenant_id, "held": held, "held_refused": refused, "unknown": unknown}
