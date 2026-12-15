"""Migration package v1: export, validate, import and reconcile (doc 06 §10–11, step 3.7).

The same package is the owner's "Download my data" file and the way a business moves to
another installation. Checksums and counts prove the files are complete; totals (sales,
payments by method, stock on hand, customer balances, expenses) are computed once from the
database at export and again from the files and from the destination database after import,
and all three must be equal. Files are read as a stream, so a large business is never all in
memory. A package is either the whole business ("full") or a delta: what changed since an
earlier package (step 9.1).
"""

import hashlib
import io
import json
import zipfile
import zlib
from collections import defaultdict
from contextlib import contextmanager
from datetime import UTC, date, datetime, timedelta
from decimal import Decimal
from uuid import UUID

from django.apps import apps
from django.conf import settings
from django.db import connections, models, transaction
from django.db.migrations.recorder import MigrationRecorder
from django.utils import timezone

from apps.audit import services as audit
from apps.platform_core.context import tenant_context
from apps.platform_core.ids import uuid7
from apps.subscriptions import services as subscriptions

from . import report as report_rules
from .entities import (
    BY_NAME,
    ENTITIES,
    EXCLUDED_MODELS,
    FORMAT,
    FORMAT_VERSION,
    TOTALS_SINCE,
)

MANIFEST = "manifest.json"
VALIDATION = "validation.json"
FOUR_PLACES = Decimal("0.0001")


class PackageError(Exception):
    """The package cannot be used. `problems` lists every reason found."""

    def __init__(self, message, problems=None):
        super().__init__(message)
        self.problems = problems or [message]


# ---------------------------------------------------------------- records


def model_of(entity):
    return apps.get_model(entity.model)


def _changed_since(entity, since):
    """Rows written after the package a delta follows: a higher change number where the record
    has one, or a last-written time after the look-back time. A record with neither (the
    permissions of a role) is always carried."""
    fields = set(entity.fields)
    changed = models.Q()
    if "server_version" in fields:
        changed |= models.Q(server_version__gt=since["change_seq"])
    if "updated_at" in fields:
        changed |= models.Q(updated_at__gte=since["cutoff"])
    return changed


def rows_of_tenant(entity, tenant_id, using="default", since=None):
    model = model_of(entity)
    qs = model._base_manager.db_manager(using).filter(**{entity.tenant_path: tenant_id})
    if since is not None and not entity.whole:
        changed = _changed_since(entity, since)
        if changed:
            qs = qs.filter(changed)
    if "__" in entity.tenant_path:
        qs = qs.distinct()
    order = ["seq"] if "seq" in entity.fields else ["id"]
    return qs.order_by(*order)


def _dump(value):
    if value is None or isinstance(value, bool | int | str | dict | list):
        return value
    if isinstance(value, Decimal):
        return str(value)
    if isinstance(value, datetime | date):
        return value.isoformat()
    if isinstance(value, UUID):
        return str(value)
    raise TypeError(f"Cannot export a {type(value).__name__}")


def to_record(entity, obj):
    meta = type(obj)._meta
    record = {name: _dump(meta.get_field(name).value_from_object(obj)) for name in entity.fields}
    for attname, (exported, key_field) in entity.by_key.items():
        related = getattr(obj, meta.get_field(attname).name)
        record[exported] = getattr(related, key_field)
    return record


def _line(record):
    return (
        json.dumps(record, sort_keys=True, separators=(",", ":"), ensure_ascii=False) + "\n"
    ).encode()


# ---------------------------------------------------------------- totals


def _fmt(value):
    return format(Decimal(str(value)).quantize(FOUR_PLACES), "f")


def _sum(records, field):
    """Sum of a money field; empty values (a shift not closed yet) count as nothing."""
    return sum((Decimal(str(r[field])) for r in records if r[field] is not None), Decimal(0))


def _count_by(records, field):
    counts = defaultdict(int)
    for r in records:
        counts[r[field]] += 1
    return dict(sorted(counts.items()))


def _n(records):
    return sum(1 for _ in records)


def _day(value):
    """The calendar day (UTC) of a timestamp, from a datetime (database) or its ISO text
    (a package file)."""
    if value is None:
        return None
    if isinstance(value, str):
        return value[:10]
    if isinstance(value, datetime) and value.tzinfo is not None:
        value = value.astimezone(UTC)
    return value.date().isoformat()


def branch_day_totals(rows):
    """Money and counts per branch and per calendar day (format 1.6, step 9.1): the reconciliation
    report (9.6) uses them to say where a difference is. A day is the UTC day of the moment the
    till recorded the event. Tenders and refunds belong to the branch and day of their sale or
    return, cash movements to the branch of their shift. Only metrics that have something in
    them are listed."""
    out = defaultdict(lambda: defaultdict(Decimal))

    def add(branch, day, metric, amount=1):
        if branch is None or day is None:
            return
        out[f"{branch}|{day}"][metric] += Decimal(str(amount))

    sale_key = {}
    for s in rows("sales.sale"):
        day = _day(s["device_created_at"] or s["server_received_at"] or s["created_at"])
        sale_key[s["id"]] = (s["branch_id"], day)
        add(s["branch_id"], day, "sales.count")
        add(s["branch_id"], day, "sales.total", s["total"])
        add(s["branch_id"], day, "sales.discounts", s["discount_total"] or 0)
    for t in rows("sales.sale_tender"):
        branch, day = sale_key.get(t["sale_id"], (None, None))
        add(
            branch,
            day,
            f"tender.{t['method']}",
            Decimal(str(t["amount"])) - Decimal(str(t["change"])),
        )
    reversal_key = {}
    for r in rows("sales.sale_reversal"):
        day = _day(r["device_created_at"] or r["server_received_at"] or r["created_at"])
        reversal_key[r["id"]] = (r["branch_id"], day)
        add(r["branch_id"], day, "reversals.count")
        add(r["branch_id"], day, "reversals.refund_total", r["refund_total"])
    for f in rows("sales.sale_refund"):
        branch, day = reversal_key.get(f["reversal_id"], (None, None))
        add(branch, day, f"refund.{f['method']}", f["amount"])
    for e in rows("expenses.expense"):
        add(e["branch_id"], _day(e["occurred_at"]), "expenses.total", e["amount"])
    shift_branch = {}
    for s in rows("cash_management.shift"):
        shift_branch[s["id"]] = s["branch_id"]
        if s["closed_at"] is not None and s["difference"] is not None:
            add(s["branch_id"], _day(s["closed_at"]), "shifts.difference", s["difference"])
    for m in rows("cash_management.cash_movement"):
        add(
            shift_branch.get(m["shift_id"]),
            _day(m["occurred_at"]),
            f"cash.{m['kind']}",
            m["amount"],
        )
    return {
        key: {
            metric: (int(value) if metric.endswith(".count") else _fmt(value))
            for metric, value in sorted(metrics.items())
        }
        for key, metrics in sorted(out.items())
    }


def compute_totals(rows):
    """Business totals from `rows(entity_name)`, which gives a fresh iterable of dicts with the
    exported field names on every call (the records are read as a stream, step 9.1). Used on the
    database at export, on the files when validating, and on the destination database after
    import: the three results must be equal."""
    sale_count, sale_total, discounts = 0, Decimal(0), Decimal(0)
    for s in rows("sales.sale"):
        sale_count += 1
        sale_total += Decimal(str(s["total"]))
        if s["discount_total"] is not None:
            discounts += Decimal(str(s["discount_total"]))
    refunds = defaultdict(Decimal)
    for r in rows("sales.sale_refund"):
        refunds[r["method"]] += Decimal(str(r["amount"]))
    cash_moves = defaultdict(Decimal)
    for m in rows("cash_management.cash_movement"):
        cash_moves[m["kind"]] += Decimal(str(m["amount"]))
    stock_moves = defaultdict(Decimal)
    stock_move_count = 0
    for m in rows("inventory.stock_movement"):
        stock_moves[m["reason"]] += Decimal(str(m["qty_delta"]))
        stock_move_count += 1
    tenders = defaultdict(Decimal)
    for t in rows("sales.sale_tender"):
        tenders[t["method"]] += Decimal(str(t["amount"])) - Decimal(str(t["change"]))
    expense_count, expense_total = 0, Decimal(0)
    by_method = defaultdict(Decimal)
    for e in rows("expenses.expense"):
        expense_count += 1
        expense_total += Decimal(str(e["amount"]))
        by_method[e["method"]] += Decimal(str(e["amount"]))
    stock = {
        f"{s['variant_id']}@{s['branch_id']}": _fmt(s["on_hand"])
        for s in rows("inventory.stock_level")
    }
    attempts = lambda: rows("payments.attempt")  # noqa: E731
    provider_refunds = lambda: rows("payments.refund")  # noqa: E731
    return {
        "sales": {"count": sale_count, "total": _fmt(sale_total)},
        "sale_lines_total": _fmt(_sum(rows("sales.sale_line"), "line_total")),
        "tenders_by_method": {m: _fmt(v) for m, v in sorted(tenders.items())},
        "expenses": {
            "count": expense_count,
            "total": _fmt(expense_total),
            "by_method": {m: _fmt(v) for m, v in sorted(by_method.items())},
        },
        "customer_balances_total": _fmt(_sum(rows("customers.customer"), "balance")),
        "customer_ledger_total": _fmt(_sum(rows("customers.ledger_entry"), "amount")),
        "supplier_balances_total": _fmt(_sum(rows("purchasing.supplier"), "balance")),
        "supplier_ledger_total": _fmt(_sum(rows("purchasing.ledger_entry"), "amount")),
        "stock_on_hand": dict(sorted(stock.items())),
        # format 1.1 (step 4.10): the Phase 4 records
        "discounts_total": _fmt(discounts),
        "reversals": {
            "count": _n(rows("sales.sale_reversal")),
            "by_kind": _count_by(rows("sales.sale_reversal"), "kind"),
            "refund_total": _fmt(_sum(rows("sales.sale_reversal"), "refund_total")),
        },
        "refunds_by_method": {m: _fmt(v) for m, v in sorted(refunds.items())},
        "shifts": {
            "count": _n(rows("cash_management.shift")),
            "by_status": _count_by(rows("cash_management.shift"), "status"),
            "opening_float": _fmt(_sum(rows("cash_management.shift"), "opening_float")),
            "counted_cash": _fmt(_sum(rows("cash_management.shift"), "counted_cash")),
            "expected_cash": _fmt(_sum(rows("cash_management.shift"), "expected_cash")),
            "difference": _fmt(_sum(rows("cash_management.shift"), "difference")),
        },
        "cash_movements_by_kind": {k: _fmt(v) for k, v in sorted(cash_moves.items())},
        "stock_movements": {
            "count": stock_move_count,
            "quantity_by_reason": {r: _fmt(v) for r, v in sorted(stock_moves.items())},
        },
        "transfers_by_status": _count_by(rows("inventory.transfer"), "status"),
        "stocktakes_by_status": _count_by(rows("inventory.stocktake"), "status"),
        "purchase_orders_by_status": _count_by(rows("purchasing.order"), "status"),
        "goods_received": {
            "count": _n(rows("purchasing.goods_receipt")),
            "total": _fmt(_sum(rows("purchasing.goods_receipt"), "total")),
        },
        "approvals": {
            "requests_by_status": _count_by(rows("approvals.request"), "status"),
            "decisions": _n(rows("approvals.decision")),
        },
        # format 1.4 (step 6.8): payments through a provider and what went back
        "provider_payments": {
            "by_status": _count_by(attempts(), "status"),
            "confirmed_total": _fmt(
                _sum((a for a in attempts() if a["status"] == "succeeded"), "confirmed_amount")
            ),
            "used_on_sales": sum(1 for a in attempts() if a["used_sale_id"]),
        },
        "provider_refunds": {
            "by_status": _count_by(provider_refunds(), "status"),
            "processed_total": _fmt(
                _sum((r for r in provider_refunds() if r["status"] == "processed"), "amount")
            ),
        },
        "tenders_by_verification": _count_by(rows("sales.sale_tender"), "verification"),
        "settlements": {
            "count": _n(rows("payments.settlement")),
            "net_total": _fmt(_sum(rows("payments.settlement"), "net_amount")),
        },
        "fee_schedules": _n(rows("pricing.fee_schedule")),
        "pricing_runs_by_status": _count_by(rows("pricing.run"), "status"),
        # format 1.5 (step 7.7): labels printed and cash drawer openings
        "label_print_jobs": {
            "count": _n(rows("labels.print_job")),
            "labels": sum(j["label_count"] for j in rows("labels.print_job")),
        },
        "drawer_openings_by_reason": _count_by(rows("cash_management.drawer_opening"), "reason"),
        # format 1.6 (step 9.1): where a difference is, by branch and day
        "by_branch_day": branch_day_totals(rows),
    }


def compare_totals(found, expected, *, where, complete=False):
    """Differences between totals worked out here and those a manifest promised. Every key
    the manifest has must match; a package of an older minor version (1.0) simply has fewer
    keys. With `complete`, the manifest must have every key worked out here."""
    problems = [
        f"totals.{key}: {_short(found.get(key))} {where}, {_short(value)} in the package"
        for key, value in expected.items()
        if found.get(key) != value
    ]
    if complete:
        problems += [f"totals.{key}: missing from the package" for key in found.keys() - expected]
    return problems


def _short(value):
    """A long total (per branch and day) is named by the places that differ, not printed."""
    if isinstance(value, dict) and len(value) > 20:
        return f"{len(value)} entries"
    return value


def database_totals(tenant_id, using="default"):
    """Totals of one business, read with that business in scope (row-level security)."""

    def rows(name):
        entity = BY_NAME[name]
        return rows_of_tenant(entity, tenant_id, using).values(*entity.fields).iterator()

    with tenant_context(tenant_id):
        return compute_totals(rows)


def differing_days(found, expected):
    """The branch-and-day entries that differ between two sets of totals, for the report."""
    a, b = found.get("by_branch_day") or {}, expected.get("by_branch_day") or {}
    return sorted(key for key in a.keys() | b.keys() if a.get(key) != b.get(key))


# ---------------------------------------------------------------- export


def _schema_version(using="default"):
    applied = MigrationRecorder(connections[using]).applied_migrations()
    latest = {}
    for app_label, name in applied:
        if app_label in {e.model.split(".")[0] for e in ENTITIES} and name > latest.get(
            app_label, ""
        ):
            latest[app_label] = name
    return dict(sorted(latest.items()))


# A delta looks back this far before the time of the package it follows, so a change that was
# still being written when that package was cut is not missed. Rows seen twice are harmless:
# applying a delta replaces a record with the same id (step 9.2).
DELTA_OVERLAP = timedelta(minutes=10)


def delta_since(base_manifest):
    """What a delta needs from the package it follows: its change number and the time to look
    back to."""
    exported_at = datetime.fromisoformat(base_manifest["exported_at"])
    return {
        "migration_id": base_manifest["migration_id"],
        "tenant_id": base_manifest["tenant_id"],
        "change_seq": base_manifest["change_seq_to"],
        "exported_at": base_manifest["exported_at"],
        "cutoff": exported_at - DELTA_OVERLAP,
    }


def read_manifest(source):
    """Only the manifest of a package (to say what a delta follows)."""
    if hasattr(source, "seek"):
        source.seek(0)
    try:
        with zipfile.ZipFile(source) as zf:
            return json.loads(zf.read(MANIFEST))
    except (zipfile.BadZipFile, KeyError) as exc:
        raise PackageError("This is not a migration package.") from exc


def export_package(tenant_id, out, *, since=None):
    """Write the business's package to the seekable binary file `out` and validate it.
    Returns the manifest.

    Without `since` the package is the whole business. With `since` (from `delta_since`) it is
    a delta: only records changed after that package (by change number where a record has one,
    and by the time it was last written), with the totals of the whole business as they stand
    at the snapshot, which the destination must reach once the delta is applied.

    The export reads one snapshot: on PostgreSQL the transaction is REPEATABLE READ, so a
    business that keeps selling exports consistently (when the caller is already inside a
    transaction, it chooses the isolation). The business is put in scope here, so row-level
    security shows its rows whoever calls this (step 9.0 found the command line exported empty
    files on PostgreSQL)."""
    from apps.organisations.models import Organisation
    from apps.platform_core.models import ChangeCounter

    if since is not None and str(since["tenant_id"]) != str(tenant_id):
        raise PackageError("That package belongs to another business.")
    connection = connections["default"]
    own_transaction = not connection.in_atomic_block
    with tenant_context(tenant_id), transaction.atomic():
        if own_transaction and connection.vendor == "postgresql":
            with connection.cursor() as cursor:
                cursor.execute("SET TRANSACTION ISOLATION LEVEL REPEATABLE READ")
        counter = ChangeCounter.objects.filter(pk=1).values_list("value", flat=True).first() or 0
        entries = []
        with zipfile.ZipFile(out, "w", compression=zipfile.ZIP_DEFLATED) as zf:
            for entity in ENTITIES:
                digest, count = hashlib.sha256(), 0
                with zf.open(entity.file, "w", force_zip64=True) as handle:
                    for obj in rows_of_tenant(entity, tenant_id, since=since).iterator(
                        chunk_size=1000
                    ):
                        data = _line(to_record(entity, obj))
                        handle.write(data)
                        digest.update(data)
                        count += 1
                entries.append(
                    {
                        "file": entity.file,
                        "entity": entity.name,
                        "count": count,
                        "sha256": digest.hexdigest(),
                    }
                )
            manifest = {
                "format": FORMAT,
                "format_version": FORMAT_VERSION,
                "migration_id": str(uuid7()),
                "kind": "full" if since is None else "delta",
                "source": {
                    "installation_id": settings.INSTALLATION_ID,
                    "deployment_mode": settings.DEPLOYMENT_MODE,
                    "app_version": getattr(settings, "APP_VERSION", "dev"),
                    "schema_version": _schema_version(),
                },
                "tenant_id": str(tenant_id),
                "organisation_ids": [
                    str(i)
                    for i in Organisation.all_tenants.filter(tenant_id=tenant_id).values_list(
                        "id", flat=True
                    )
                ],
                "exported_at": timezone.now().isoformat(),
                "change_seq_from": 0 if since is None else since["change_seq"],
                "change_seq_to": counter,
                "entities": entries,
                "totals": database_totals(tenant_id),
                # The plan the business runs on (its licence's on a local server), which it
                # keeps when it arrives somewhere that reads plans from its database (9.2).
                "plan_in_force": subscriptions.plan_in_force().code,
                "not_included": {
                    **{
                        f"{e.name}.{name}": reason
                        for e in ENTITIES
                        for name, reason in e.excluded.items()
                    },
                    **EXCLUDED_MODELS,
                },
            }
            if since is not None:
                # A delta's `entities` counts what it carries; these count the whole
                # business, for the destination to reach (step 9.2).
                manifest["whole_counts"] = {
                    e.name: rows_of_tenant(e, tenant_id).count() for e in ENTITIES
                }
                manifest["base"] = {
                    "migration_id": since["migration_id"],
                    "change_seq": since["change_seq"],
                    "exported_at": since["exported_at"],
                    "looked_back_to": since["cutoff"].isoformat(),
                }
            zf.writestr(MANIFEST, json.dumps(manifest, indent=2, sort_keys=True))
    report = validate_package(out)
    if not report["ok"]:
        raise PackageError("The export did not pass its own validation.", report["problems"])
    out.seek(0)
    with zipfile.ZipFile(out, "a") as zf:
        zf.writestr(VALIDATION, json.dumps(report, indent=2, sort_keys=True))
    out.seek(0)
    return manifest


# ---------------------------------------------------------------- reading


def _major(version):
    return str(version).split(".")[0]


def _minor_of(version):
    try:
        return int(str(version).split(".")[1])
    except (IndexError, ValueError):
        return 0


def _minor(manifest):
    return _minor_of(manifest.get("format_version"))


class Rows:
    """The records of one file in a package, read from the zip one line at a time on every
    pass, so a large business is never all in memory (step 9.1: 2 GB for 550,000 rows before)."""

    def __init__(self, zf, file, count):
        self._zf, self._file, self._count = zf, file, count

    def __iter__(self):
        if self._file is None:
            return
        with self._zf.open(self._file) as handle:
            for line in handle:
                if line.strip():
                    yield json.loads(line)

    def __len__(self):
        return self._count


@contextmanager
def open_package(source):
    """Open a package, check its format and every file's checksum and count, and give
    (manifest, {entity name: Rows}). Raises PackageError listing every problem found."""
    if hasattr(source, "seek"):
        source.seek(0)
    try:
        zf = zipfile.ZipFile(source)
    except zipfile.BadZipFile as exc:
        raise PackageError("This is not a zip file.") from exc
    with zf:
        try:
            manifest = json.loads(zf.read(MANIFEST))
        except KeyError as exc:
            raise PackageError("manifest.json is missing.") from exc
        except (zipfile.BadZipFile, zlib.error, EOFError, ValueError) as exc:
            raise PackageError("manifest.json cannot be read (damaged).") from exc
        if manifest.get("format") != FORMAT:
            raise PackageError(f"Not a migration package (format {manifest.get('format')!r}).")
        if _major(manifest.get("format_version")) != _major(FORMAT_VERSION):
            raise PackageError(
                f"Format version {manifest.get('format_version')} cannot be read by this "
                f"version ({FORMAT_VERSION})."
            )
        problems, records = [], {}
        listed = {e["entity"]: e for e in manifest.get("entities", [])}
        older = _minor(manifest)
        for entity in ENTITIES:
            entry = listed.get(entity.name)
            if entry is None and older < _minor_of(entity.since):
                records[entity.name] = Rows(zf, None, 0)  # added in a later format: none here
                continue
            if entry is None:
                problems.append(f"{entity.name}: missing from the manifest")
                continue
            if entry["file"] != entity.file:
                problems.append(f"{entity.name}: unexpected file name {entry['file']}")
                continue
            digest, lines = hashlib.sha256(), 0
            try:
                with zf.open(entity.file) as handle:
                    for chunk in iter(lambda: handle.read(1 << 20), b""):
                        digest.update(chunk)
                        lines += chunk.count(b"\n")
            except KeyError:
                problems.append(f"{entity.file}: missing")
                continue
            except (zipfile.BadZipFile, zlib.error, EOFError):
                problems.append(f"{entity.file}: cannot be read (damaged)")
                continue
            if digest.hexdigest() != entry["sha256"]:
                problems.append(f"{entity.file}: checksum does not match")
                continue
            if lines != entry["count"]:
                problems.append(f"{entity.file}: {lines} records, manifest says {entry['count']}")
            records[entity.name] = Rows(zf, entity.file, entry["count"])
        unknown = set(listed) - set(BY_NAME)
        if unknown:
            problems.append(f"Unknown kinds of record: {', '.join(sorted(unknown))}")
        if problems:
            raise PackageError("The package is damaged or incomplete.", problems)
        yield manifest, records


# ---------------------------------------------------------------- validate


def _relations(entity):
    """(field attname, related model label) for each foreign key in the exported fields."""
    model = model_of(entity)
    for name in entity.fields:
        field = model._meta.get_field(name)
        if isinstance(field, models.ForeignKey) and field.attname == name:
            yield name, field.related_model._meta.label


def _check_tenant(manifest, records):
    problems = []
    for entity in ENTITIES:
        if entity.tenant_path == "tenant_id":
            wrong = sum(1 for r in records[entity.name] if r["tenant_id"] != manifest["tenant_id"])
            if wrong:
                problems.append(f"{entity.name}: {wrong} records belong to another business")
    return problems


def _check_relations(records):
    by_model = {e.model: e for e in ENTITIES}
    ids = {e.model: {r["id"] for r in records[e.name]} for e in ENTITIES}
    problems = []
    for entity in ENTITIES:
        links = [(name, target) for name, target in _relations(entity) if target in by_model]
        # (platform data such as permissions is checked at import)
        missing = {name: set() for name, _ in links}
        for r in records[entity.name]:
            for name, target in links:
                if r[name] is not None and r[name] not in ids[target]:
                    missing[name].add(r[name])
        for name, found in missing.items():
            if found:
                problems.append(
                    f"{entity.name}.{name}: {len(found)} references to records not in the package"
                )
    return problems


def _check_ledgers(records):
    problems = []
    ledger = defaultdict(Decimal)
    for e in records["customers.ledger_entry"]:
        ledger[e["customer_id"]] += Decimal(e["amount"])
    for c in records["customers.customer"]:
        if Decimal(c["balance"]) != ledger.get(c["id"], Decimal(0)):
            problems.append(f"customer {c['id']}: balance is not the sum of their ledger")
    owed = defaultdict(Decimal)
    for e in records["purchasing.ledger_entry"]:
        owed[e["supplier_id"]] += Decimal(e["amount"])
    for c in records["purchasing.supplier"]:
        if Decimal(c["balance"]) != owed.get(c["id"], Decimal(0)):
            problems.append(f"supplier {c['id']}: balance is not the sum of their ledger")
    moved = defaultdict(Decimal)
    for m in records["inventory.stock_movement"]:
        moved[(m["variant_id"], m["branch_id"])] += Decimal(m["qty_delta"])
    for s in records["inventory.stock_level"]:
        if Decimal(s["on_hand"]) != moved.get((s["variant_id"], s["branch_id"]), Decimal(0)):
            problems.append(
                f"stock {s['variant_id']}@{s['branch_id']}: not the sum of its movements"
            )
    return problems


def _check_audit_chain(records):
    from apps.audit.models import AuditEvent

    entity = BY_NAME["audit.event"]
    prev = audit.GENESIS_HASH
    # The file is written in order of `seq`, so the chain is read as a stream.
    for expected, record in enumerate(records[entity.name], start=1):
        event = AuditEvent(**_instance_kwargs(entity, record))
        if (
            event.seq != expected
            or event.prev_hash != prev
            or audit.event_hash(prev, event) != event.hash
        ):
            return [f"audit trail broken at entry {event.seq}"]
        prev = event.hash
    return []


def validate_package(source):
    """Check a package without importing it. Returns a report; `ok` is True only if format,
    checksums, counts, relationships, ledgers, the audit trail and totals all agree.

    A delta holds only what changed, so it is checked for what a part can show (format,
    checksums, counts, the business it belongs to). Its links, ledgers, audit trail and totals
    are checked after it is applied, against the whole business (step 9.2)."""
    try:
        with open_package(source) as (manifest, records):
            return _validate(manifest, records)
    except PackageError as exc:
        return {"ok": False, "problems": exc.problems}


def _validate(manifest, records):
    kind = manifest.get("kind", "full")
    problems = _check_tenant(manifest, records)
    totals = None
    if kind == "full":
        problems += _check_relations(records)
        problems += _check_ledgers(records)
        problems += _check_audit_chain(records)
        totals = compute_totals(lambda name: iter(records[name]))
        current = _minor(manifest) >= _minor_of(TOTALS_SINCE)
        differences = compare_totals(
            totals, manifest.get("totals") or {}, where="in the files", complete=current
        )
        if differences:
            problems.append("Totals in the files do not match the manifest")
            problems += differences[:20]  # which ones (step 9.0)
            where = differing_days(totals, manifest.get("totals") or {})
            if where:
                problems.append("Branch and day entries that differ: " + ", ".join(where[:10]))
    elif not (manifest.get("base") and manifest.get("whole_counts")):
        problems.append("A delta must say which package it follows and what it adds up to.")
    return {
        "ok": not problems,
        "problems": problems,
        "kind": kind,
        "migration_id": manifest["migration_id"],
        "tenant_id": manifest["tenant_id"],
        "counts": {name: len(rows) for name, rows in records.items()},
        "totals": totals,
    }


# ---------------------------------------------------------------- import


def _instance_kwargs(entity, record):
    """A field added in a later format version is missing from an older package: it is left
    out, so the model's default applies (null for the fields added so far)."""
    meta = model_of(entity)._meta
    return {
        name: meta.get_field(name).to_python(record[name])
        for name in entity.fields
        if name in record
    }


@contextmanager
def _keep_timestamps():
    """Imported rows keep their own created/updated times."""
    switched = []
    for entity in ENTITIES:
        for field in model_of(entity)._meta.concrete_fields:
            if getattr(field, "auto_now", False) or getattr(field, "auto_now_add", False):
                switched.append((field, field.auto_now, field.auto_now_add))
                field.auto_now = field.auto_now_add = False
    try:
        yield
    finally:
        for field, auto_now, auto_now_add in switched:
            field.auto_now, field.auto_now_add = auto_now, auto_now_add


def _preflight(manifest, records, using):
    from apps.access_control.models import Permission
    from apps.accounts.models import User
    from apps.organisations.models import Tenant
    from apps.subscriptions.models import Plan

    problems = []
    if Tenant.objects.using(using).filter(pk=manifest["tenant_id"]).exists():
        problems.append("This business is already on this installation.")
    users = list(records["accounts.user"])
    taken = User.objects.using(using).filter(
        models.Q(pk__in=[u["id"] for u in users])
        | models.Q(email__in=[u["email"] for u in users if u["email"]])
        | models.Q(phone__in=[u["phone"] for u in users if u["phone"]])
    )
    if taken.exists():
        problems.append(
            f"{taken.count()} people already have an account here (same id, email or phone)."
        )
    codes = {r["permission_id"] for r in records["access_control.role_permission"]}
    known = set(
        Permission.objects.using(using).filter(code__in=codes).values_list("code", flat=True)
    )
    if codes - known:
        problems.append(f"Unknown permissions: {', '.join(sorted(codes - known))}")
    plans = {r["plan_code"] for r in records["subscriptions.tenant_subscription"]}
    found = set(Plan.objects.using(using).filter(code__in=plans).values_list("code", flat=True))
    if plans - found:
        problems.append(f"Unknown plans: {', '.join(sorted(plans - found))}")
    return problems


IMPORT_BATCH = 2000


def _record_values(entity, record, resolve):
    """The model field values of one record, as they are written on this installation."""
    model = model_of(entity)
    values = _instance_kwargs(entity, record)
    for attname, (exported, key_field) in entity.by_key.items():
        related = model._meta.get_field(attname).related_model
        values[attname] = resolve(related, key_field, record[exported])
    values.update(entity.on_import)
    return values


def _resolver(using):
    """Looks up by-key references (a plan by its code) once each."""
    resolved = {}

    def resolve(related, key_field, value):
        key = (related, key_field, value)
        if key not in resolved:
            resolved[key] = related.objects.using(using).get(**{key_field: value}).pk
        return resolved[key]

    return resolve


def _raise_change_counter(manifest, highest, using):
    """Later changes here must number after everything that arrived."""
    from apps.platform_core.models import ChangeCounter

    counter, _ = ChangeCounter.objects.using(using).select_for_update().get_or_create(pk=1)
    if counter.value < max(highest, manifest["change_seq_to"]):
        counter.value = max(highest, manifest["change_seq_to"])
        counter.save(update_fields=["value"], using=using)


def import_package(source, using="default", *, dry_run=False, explanations=None):
    """Import a package into an installation that does not have this business yet, then
    reconcile. All or nothing: any problem rolls everything back. Returns the report.
    Records are read and written in pieces, still in one transaction (step 9.1). The import
    is remembered, so that deltas can follow it (step 9.2). A dry run does all of it and
    then keeps nothing."""
    from apps.accounts.models import User
    from apps.audit.models import AuditChainHead

    from .arrival import record_package

    report = validate_package(source)
    if not report["ok"]:
        raise PackageError("The package did not pass validation.", report["problems"])
    if report["kind"] != "full":
        raise PackageError(
            "This is a delta: it is applied onto a business that was imported first (step 9.2)."
        )
    with open_package(source) as (manifest, records):
        problems = _preflight(manifest, records, using)
        if problems:
            raise PackageError("The package cannot be imported here.", problems)

        highest = 0
        last_event = None
        resolve = _resolver(using)

        # Every imported row belongs to the package's business: write in its scope, so
        # row-level security (step 8.2) accepts them.
        with (
            tenant_context(manifest["tenant_id"]),
            transaction.atomic(using=using),
            _keep_timestamps(),
        ):
            for entity in ENTITIES:
                model = model_of(entity)
                batch = []
                for record in records[entity.name]:
                    obj = model(**_record_values(entity, record, resolve))
                    if model is User:
                        obj.set_unusable_password()
                    highest = max(
                        highest, record.get("server_version") or 0, record.get("seq") or 0
                    )
                    if entity.name == "audit.event":
                        last_event = record
                    batch.append(obj)
                    if len(batch) >= IMPORT_BATCH:
                        model._base_manager.db_manager(using).bulk_create(batch, batch_size=500)
                        batch = []
                if batch:
                    model._base_manager.db_manager(using).bulk_create(batch, batch_size=500)

            AuditChainHead.objects.using(using).create(
                tenant_id=manifest["tenant_id"],
                last_seq=last_event["seq"] if last_event else 0,
                last_hash=last_event["hash"] if last_event else audit.GENESIS_HASH,
            )
            _raise_change_counter(manifest, highest, using)

            result = reconcile(manifest, using)
            data = judged_report(manifest, source, result, explanations, using)
            if not data["passed"]:
                raise failed("Reconciliation failed; nothing was imported.", result, data)
            record_package(manifest, using)
            report_rules.save(data, using=using)
            if dry_run:
                transaction.set_rollback(True, using=using)
    return {**result, "ok": True, "report": data, "dry_run": dry_run}


def judged_report(manifest, source, result, explanations, using="default"):
    """The report of what `reconcile` found, with staff's explanations applied. What is wrong
    with the result is added to `result["problems"]`."""
    problems, data = report_rules.assess(
        manifest, source, result, explanations, schema=_schema_version(using), using=using
    )
    result["problems"] += problems
    return data


def failed(message, result, data):
    """The error for a package that didn't reconcile. It carries the report, which the
    command writes even though nothing is kept."""
    error = PackageError(message, result["problems"])
    error.report = data
    return error


def reconcile(manifest, using="default"):
    """Compare the destination with the manifest: counts per kind of record, every total,
    and the audit trail."""
    tenant_id = manifest["tenant_id"]
    problems, differences, counts = [], [], {}
    expected = manifest.get("whole_counts") or {
        e["entity"]: e["count"] for e in manifest["entities"]
    }
    with tenant_context(tenant_id):
        for name, wanted in expected.items():
            count = rows_of_tenant(BY_NAME[name], tenant_id, using).count()
            counts[name] = {"package": wanted, "here": count}
            if count != wanted:
                problems.append(f"{name}: {count} here, {wanted} expected")
                differences.append(report_rules.difference("count", name, count, wanted))
    totals = database_totals(tenant_id, using)
    differences += [
        report_rules.difference("total", key, totals.get(key), value)
        for key, value in manifest["totals"].items()
        if totals.get(key) != value
    ]
    problems += compare_totals(totals, manifest["totals"], where="here")
    where = differing_days(totals, manifest["totals"])
    if where:
        problems.append("Branch and day entries that differ: " + ", ".join(where[:10]))
    intact, bad_seq = audit.verify_chain(tenant_id, using=using)
    if not intact:
        problems.append(f"audit trail broken at entry {bad_seq}")
        differences.append(
            report_rules.difference("audit", "chain", f"broken at entry {bad_seq}", "intact")
        )
    return {
        "ok": not problems,
        "problems": problems,
        "tenant_id": tenant_id,
        "totals": totals,
        "counts": counts,
        "differences": differences,
    }


def package_bytes(tenant_id):
    """The package in memory (small businesses, tests)."""
    buffer = io.BytesIO()
    export_package(tenant_id, buffer)
    return buffer.getvalue()
