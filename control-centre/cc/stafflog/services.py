"""The staff audit log: `record` adds an entry, `verify_chain` checks nothing was altered."""

import hashlib
import json

from django.db import transaction
from django.utils import timezone

from cc.core.network import client_ip

from .models import GENESIS_HASH, LogHead, StaffEvent

_HASHED = ("seq", "at", "actor", "action", "object_type", "object_id", "fields", "reason", "ip")


def _canonical(event):
    data = {name: getattr(event, name) for name in _HASHED}
    data["at"] = event.at.isoformat()
    return json.dumps(data, sort_keys=True, separators=(",", ":"))


def _hash(prev_hash, event):
    return hashlib.sha256((prev_hash + _canonical(event)).encode()).hexdigest()


def record(actor, action, *, obj=None, fields=(), reason="", request=None):
    """Add an entry. `actor` is a user or a name (for commands run on the server)."""
    name = getattr(actor, "get_username", lambda: str(actor))()
    with transaction.atomic():
        head, _ = LogHead.objects.select_for_update().get_or_create(pk=1)
        event = StaffEvent(
            seq=head.last_seq + 1,
            at=timezone.now(),
            actor=name,
            action=action,
            object_type=obj._meta.label_lower if obj is not None else "",
            object_id=str(obj.pk) if obj is not None else "",
            object_label=str(obj)[:200] if obj is not None else "",
            fields=sorted(fields),
            reason=reason[:500],
            ip=client_ip(request) if request is not None else "",
            prev_hash=head.last_hash,
        )
        event.hash = _hash(head.last_hash, event)
        event.save()
        head.last_seq, head.last_hash = event.seq, event.hash
        head.save(update_fields=["last_seq", "last_hash"])
    return event


def verify_chain():
    """(True, None) if every entry is present, in order and unchanged; else (False, seq)."""
    prev, expected = GENESIS_HASH, 1
    for event in StaffEvent.objects.order_by("seq").iterator():
        if event.seq != expected or event.prev_hash != prev or _hash(prev, event) != event.hash:
            return False, event.seq
        prev, expected = event.hash, expected + 1
    head = LogHead.objects.filter(pk=1).first()
    if head is not None and (head.last_seq != expected - 1 or head.last_hash != prev):
        return False, expected
    return True, None
