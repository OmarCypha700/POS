"""Writing and verifying audit events.

Call record() inside the same transaction as the change being audited, so the change and its
audit event commit or fail together.
"""

import hashlib
import json
from datetime import date, datetime
from decimal import Decimal
from uuid import UUID

from django.db import transaction
from django.utils import timezone

from apps.platform_core.context import (
    TenantContextMissing,
    current_correlation_id,
    current_tenant_id,
    tenant_context,
)

from .models import AuditChainHead, AuditEvent

GENESIS_HASH = "0" * 64


def _jsonable(value):
    if isinstance(value, dict):
        return {str(k): _jsonable(v) for k, v in value.items()}
    if isinstance(value, list | tuple | set):
        return [_jsonable(v) for v in value]
    if isinstance(value, UUID | Decimal | datetime | date):
        return str(value)
    return value


def snapshot(instance, fields):
    """JSON-safe dict of selected model fields, for before/after values."""
    return _jsonable({f: getattr(instance, f) for f in fields})


def _canonical(event):
    body = {
        "id": str(event.id),
        "tenant_id": str(event.tenant_id),
        "seq": event.seq,
        "occurred_at": event.occurred_at.isoformat(),
        "action": event.action,
        "target_type": event.target_type,
        "target_id": event.target_id,
        "actor_membership_id": str(event.actor_membership_id or ""),
        "device_id": str(event.device_id or ""),
        "branch_id": str(event.branch_id or ""),
        "approval_request_id": str(event.approval_request_id or ""),
        "before": event.before,
        "after": event.after,
        "reason": event.reason,
        "correlation_id": event.correlation_id,
    }
    return json.dumps(body, sort_keys=True, separators=(",", ":"))


def _hash(prev_hash, event):
    return hashlib.sha256((prev_hash + _canonical(event)).encode()).hexdigest()


def event_hash(prev_hash, event):
    """The chain hash of `event` after `prev_hash` (used to check exported audit trails)."""
    return _hash(prev_hash, event)


def _id(value):
    return getattr(value, "pk", value)


@transaction.atomic
def record(
    *,
    action,
    target_type,
    target_id="",
    actor=None,
    device=None,
    branch=None,
    before=None,
    after=None,
    reason="",
    approval_request_id=None,
):
    tenant_id = current_tenant_id()
    if tenant_id is None:
        raise TenantContextMissing("audit.record needs a tenant context")
    head, _ = AuditChainHead.objects.select_for_update().get_or_create(tenant_id=tenant_id)
    event = AuditEvent(
        tenant_id=tenant_id,
        seq=head.last_seq + 1,
        occurred_at=timezone.now(),
        action=action,
        target_type=target_type,
        target_id=str(_id(target_id) or ""),
        actor_membership_id=_id(actor),
        device_id=_id(device),
        branch_id=_id(branch),
        approval_request_id=approval_request_id,
        before=_jsonable(before),
        after=_jsonable(after),
        reason=reason,
        correlation_id=current_correlation_id() or "",
        prev_hash=head.last_hash,
    )
    # Hash over the values as they will read back from the database (microsecond precision).
    event.hash = _hash(head.last_hash, event)
    event.save()
    head.last_seq = event.seq
    head.last_hash = event.hash
    head.save(update_fields=["last_seq", "last_hash"])
    return event


def verify_chain(tenant_id, using="default"):
    """Return (True, None) if the tenant's chain is intact, else (False, first_bad_seq)."""
    prev = GENESIS_HASH
    expected_seq = 1
    # In that business's scope: callers may run with no business set (commands, imports).
    with tenant_context(tenant_id):
        events = AuditEvent.all_tenants.db_manager(using).filter(tenant_id=tenant_id)
        for event in events.order_by("seq").iterator():
            if (
                event.seq != expected_seq
                or event.prev_hash != prev
                or _hash(prev, event) != event.hash
            ):
                return False, event.seq
            prev = event.hash
            expected_seq += 1
    return True, None
