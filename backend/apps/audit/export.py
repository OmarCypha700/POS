"""Audit export for a period (step 5.4, doc 19 §5.5, D-P5): one zip with

- audit.jsonl: every entry with every field its fingerprint covers, and seq, prev_hash, hash;
- audit.csv: the same entries to read (in Excel: UTF-8 with a byte-order mark), in plain
  sentences with names;
- manifest.json: the business, the period, the first and last entry, the anchor (the entry
  just before the period and its fingerprint, all zeros for a business's first entry), the
  server's own check of the whole chain at export, and the SHA-256 of each file;
- verify_audit.py: the checker (standard-library Python), so anyone can check the zip.

The period's entries are a continuous run of the chain, from the first entry on or after the
start to the last on or before the end, so the checker can follow every link."""

import csv
import hashlib
import io
import json
import pathlib
import zipfile
from datetime import timedelta

from django.utils import timezone

from apps.platform_core.errors import DomainError

from . import sentences
from .models import AuditEvent
from .services import GENESIS_HASH, _canonical, verify_chain

FORMAT = "acpos-audit-export"
FORMAT_VERSION = "1.0"
MAX_PERIOD = timedelta(days=366)
BATCH = 500
CHECKER = pathlib.Path(__file__).with_name("verify_audit.py")
CSV_COLUMNS = [
    "entry",
    "when",
    "who",
    "what",
    "kind",
    "branch",
    "device",
    "record",
    "changes",
    "reason",
    "action_code",
    "fingerprint",
]


def check_period(start, end):
    if start is None or end is None:
        raise DomainError("Choose the first and last day to download.", code="invalid_value")
    if end < start:
        raise DomainError("The last day is before the first.", code="invalid_value")
    if end - start > MAX_PERIOD:
        raise DomainError("Download at most a year at a time.", code="invalid_value")


def _jsonl_line(event):
    body = json.loads(_canonical(event))
    body.update({"prev_hash": event.prev_hash, "hash": event.hash})
    return json.dumps(body, sort_keys=True, ensure_ascii=False)


def _csv_row(event, names):
    return {
        "entry": event.seq,
        "when": timezone.localtime(event.occurred_at).strftime("%Y-%m-%d %H:%M:%S"),
        "who": names.get("person", event.actor_membership_id) or "",
        "what": sentences.sentence(event, names),
        "kind": sentences.AREAS.get(sentences.area_of(event.action) or "", ""),
        "branch": names.get("branch", event.branch_id) or "",
        "device": names.get("device", event.device_id) or "",
        "record": names.target(event) or "",
        "changes": "; ".join(_change_text(c) for c in sentences.changes(event, names)),
        "reason": event.reason,
        "action_code": event.action,
        "fingerprint": event.hash,
    }


def _change_text(change):
    if change["before"] is None:
        return f"{change['label']}: {change['after']}"
    if change["after"] is None:
        return f"{change['label']}: was {change['before']}"
    return f"{change['label']}: {change['before']} -> {change['after']}"


def export_audit(tenant_id, *, start, end, business_name, out):
    """Write the zip to `out` (a binary file); return the manifest."""
    check_period(start, end)
    in_period = AuditEvent.objects.filter(occurred_at__gte=start, occurred_at__lte=end)
    first_seq = in_period.order_by("seq").values_list("seq", flat=True).first()
    last_seq = in_period.order_by("-seq").values_list("seq", flat=True).first()
    if first_seq is None:
        events = AuditEvent.objects.none()
        anchor = None
    else:
        events = AuditEvent.objects.filter(seq__gte=first_seq, seq__lte=last_seq).order_by("seq")
        anchor_seq = first_seq - 1
        anchor_hash = (
            GENESIS_HASH if anchor_seq == 0 else AuditEvent.objects.get(seq=anchor_seq).hash
        )
        anchor = {"seq": anchor_seq, "hash": anchor_hash}

    jsonl = io.BytesIO()
    text = io.StringIO()
    writer = csv.DictWriter(text, fieldnames=CSV_COLUMNS)
    writer.writeheader()
    count, last_hash, batch = 0, None, []

    def flush():
        names = sentences.Names(batch)
        for event in batch:
            jsonl.write((_jsonl_line(event) + "\n").encode("utf-8"))
            writer.writerow(_csv_row(event, names))
        batch.clear()

    for event in events.iterator(chunk_size=BATCH):
        batch.append(event)
        count += 1
        last_hash = event.hash
        if len(batch) >= BATCH:
            flush()
    flush()

    intact, bad_seq = verify_chain(tenant_id)
    files = {
        "audit.jsonl": jsonl.getvalue(),
        "audit.csv": ("﻿" + text.getvalue()).encode("utf-8"),
        "verify_audit.py": CHECKER.read_bytes(),
    }
    manifest = {
        "format": FORMAT,
        "format_version": FORMAT_VERSION,
        "business": {"tenant_id": str(tenant_id), "name": business_name},
        "period": {"from": start.isoformat(), "to": end.isoformat()},
        "exported_at": timezone.now().isoformat(),
        "count": count,
        "first_seq": first_seq,
        "last_seq": last_seq,
        "anchor": anchor or {"seq": 0, "hash": GENESIS_HASH},
        "last_hash": last_hash,
        "chain_check": {"intact": intact, "first_bad_seq": bad_seq},
        "files": {name: hashlib.sha256(data).hexdigest() for name, data in files.items()},
        "how_to_check": "python verify_audit.py <this zip>",
    }
    with zipfile.ZipFile(out, "w", zipfile.ZIP_DEFLATED) as archive:
        archive.writestr("manifest.json", json.dumps(manifest, indent=2, ensure_ascii=False))
        for name, data in files.items():
            archive.writestr(name, data)
    return manifest
