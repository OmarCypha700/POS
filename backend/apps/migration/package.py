"""Migration package v1: export, validate, import and reconcile (doc 06 §10–11, step 3.7).

The same package is the owner's "Download my data" file and the way a business moves to
another installation. Checksums and counts prove the files are complete; totals (sales,
payments by method, stock on hand, customer balances, expenses) are computed once from the
database at export and again from the files and from the destination database after import,
and all three must be equal.
"""

import hashlib
import io
import json
import zipfile
from collections import defaultdict
from contextlib import contextmanager
from datetime import date, datetime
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

from .entities import BY_NAME, ENTITIES, EXCLUDED_MODELS, FORMAT, FORMAT_VERSION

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


def rows_of_tenant(entity, tenant_id, using="default"):
    model = model_of(entity)
    qs = model._base_manager.db_manager(using).filter(**{entity.tenant_path: tenant_id})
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


def compute_totals(rows):
    """Business totals from `rows(entity_name)`, an iterable of dicts with the exported field
    names. Used on the database at export, on the files when validating, and on the
    destination database after import: the three results must be equal."""
    sales = list(rows("sales.sale"))
    reversals = list(rows("sales.sale_reversal"))
    refunds = defaultdict(Decimal)
    for r in rows("sales.sale_refund"):
        refunds[r["method"]] += Decimal(str(r["amount"]))
    shifts = list(rows("cash_management.shift"))
    cash_moves = defaultdict(Decimal)
    for m in rows("cash_management.cash_movement"):
        cash_moves[m["kind"]] += Decimal(str(m["amount"]))
    stock_moves = defaultdict(Decimal)
    stock_move_count = 0
    for m in rows("inventory.stock_movement"):
        stock_moves[m["reason"]] += Decimal(str(m["qty_delta"]))
        stock_move_count += 1
    receipts = list(rows("purchasing.goods_receipt"))
    tenders = defaultdict(Decimal)
    for t in rows("sales.sale_tender"):
        tenders[t["method"]] += Decimal(str(t["amount"])) - Decimal(str(t["change"]))
    expenses = list(rows("expenses.expense"))
    by_method = defaultdict(Decimal)
    for e in expenses:
        by_method[e["method"]] += Decimal(str(e["amount"]))
    attempts = list(rows("payments.attempt"))
    provider_refunds = list(rows("payments.refund"))
    settlements = list(rows("payments.settlement"))
    label_jobs = list(rows("labels.print_job"))
    stock = {
        f"{s['variant_id']}@{s['branch_id']}": _fmt(s["on_hand"])
        for s in rows("inventory.stock_level")
    }
    return {
        "sales": {
            "count": len(sales),
            "total": _fmt(sum((Decimal(str(s["total"])) for s in sales), Decimal(0))),
        },
        "sale_lines_total": _fmt(
            sum((Decimal(str(line["line_total"])) for line in rows("sales.sale_line")), Decimal(0))
        ),
        "tenders_by_method": {m: _fmt(v) for m, v in sorted(tenders.items())},
        "expenses": {
            "count": len(expenses),
            "total": _fmt(sum((Decimal(str(e["amount"])) for e in expenses), Decimal(0))),
            "by_method": {m: _fmt(v) for m, v in sorted(by_method.items())},
        },
        "customer_balances_total": _fmt(
            sum((Decimal(str(c["balance"])) for c in rows("customers.customer")), Decimal(0))
        ),
        "customer_ledger_total": _fmt(
            sum((Decimal(str(e["amount"])) for e in rows("customers.ledger_entry")), Decimal(0))
        ),
        "supplier_balances_total": _fmt(
            sum((Decimal(str(c["balance"])) for c in rows("purchasing.supplier")), Decimal(0))
        ),
        "supplier_ledger_total": _fmt(
            sum((Decimal(str(e["amount"])) for e in rows("purchasing.ledger_entry")), Decimal(0))
        ),
        "stock_on_hand": dict(sorted(stock.items())),
        # format 1.1 (step 4.10): the Phase 4 records
        "discounts_total": _fmt(_sum(sales, "discount_total")),
        "reversals": {
            "count": len(reversals),
            "by_kind": _count_by(reversals, "kind"),
            "refund_total": _fmt(_sum(reversals, "refund_total")),
        },
        "refunds_by_method": {m: _fmt(v) for m, v in sorted(refunds.items())},
        "shifts": {
            "count": len(shifts),
            "by_status": _count_by(shifts, "status"),
            "opening_float": _fmt(_sum(shifts, "opening_float")),
            "counted_cash": _fmt(_sum(shifts, "counted_cash")),
            "expected_cash": _fmt(_sum(shifts, "expected_cash")),
            "difference": _fmt(_sum(shifts, "difference")),
        },
        "cash_movements_by_kind": {k: _fmt(v) for k, v in sorted(cash_moves.items())},
        "stock_movements": {
            "count": stock_move_count,
            "quantity_by_reason": {r: _fmt(v) for r, v in sorted(stock_moves.items())},
        },
        "transfers_by_status": _count_by(rows("inventory.transfer"), "status"),
        "stocktakes_by_status": _count_by(rows("inventory.stocktake"), "status"),
        "purchase_orders_by_status": _count_by(rows("purchasing.order"), "status"),
        "goods_received": {"count": len(receipts), "total": _fmt(_sum(receipts, "total"))},
        "approvals": {
            "requests_by_status": _count_by(rows("approvals.request"), "status"),
            "decisions": sum(1 for _ in rows("approvals.decision")),
        },
        # format 1.4 (step 6.8): payments through a provider and what went back
        "provider_payments": {
            "by_status": _count_by(attempts, "status"),
            "confirmed_total": _fmt(
                _sum([a for a in attempts if a["status"] == "succeeded"], "confirmed_amount")
            ),
            "used_on_sales": sum(1 for a in attempts if a["used_sale_id"]),
        },
        "provider_refunds": {
            "by_status": _count_by(provider_refunds, "status"),
            "processed_total": _fmt(
                _sum([r for r in provider_refunds if r["status"] == "processed"], "amount")
            ),
        },
        "tenders_by_verification": _count_by(rows("sales.sale_tender"), "verification"),
        "settlements": {
            "count": len(settlements),
            "net_total": _fmt(_sum(settlements, "net_amount")),
        },
        "fee_schedules": sum(1 for _ in rows("pricing.fee_schedule")),
        "pricing_runs_by_status": _count_by(rows("pricing.run"), "status"),
        # format 1.5 (step 7.7): labels printed and cash drawer openings
        "label_print_jobs": {
            "count": len(label_jobs),
            "labels": sum(j["label_count"] for j in label_jobs),
        },
        "drawer_openings_by_reason": _count_by(rows("cash_management.drawer_opening"), "reason"),
    }


def _sum(records, field):
    """Sum of a money field; empty values (a shift not closed yet) count as nothing."""
    return sum((Decimal(str(r[field])) for r in records if r[field] is not None), Decimal(0))


def _count_by(records, field):
    counts = defaultdict(int)
    for r in records:
        counts[r[field]] += 1
    return dict(sorted(counts.items()))


def compare_totals(found, expected, *, where, complete=False):
    """Differences between totals worked out here and those a manifest promised. Every key
    the manifest has must match; a package of an older minor version (1.0) simply has fewer
    keys. With `complete`, the manifest must have every key worked out here."""
    problems = [
        f"totals.{key}: {found.get(key)} {where}, {value} in the package"
        for key, value in expected.items()
        if found.get(key) != value
    ]
    if complete:
        problems += [f"totals.{key}: missing from the package" for key in found.keys() - expected]
    return problems


def database_totals(tenant_id, using="default"):
    """Totals of one business, read with that business in scope (row-level security)."""

    def rows(name):
        entity = BY_NAME[name]
        return rows_of_tenant(entity, tenant_id, using).values(*entity.fields).iterator()

    with tenant_context(tenant_id):
        return compute_totals(rows)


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


def export_package(tenant_id, out):
    """Write the business's full package to the seekable binary file `out` and validate it.
    Returns the manifest. Reads one consistent snapshot (on PostgreSQL this needs
    REPEATABLE READ, which the Phase 9 exporter sets)."""
    from apps.organisations.models import Organisation
    from apps.platform_core.models import ChangeCounter

    with transaction.atomic():
        counter = ChangeCounter.objects.filter(pk=1).values_list("value", flat=True).first() or 0
        entries = []
        with zipfile.ZipFile(out, "w", compression=zipfile.ZIP_DEFLATED) as zf:
            for entity in ENTITIES:
                digest, count = hashlib.sha256(), 0
                with zf.open(entity.file, "w") as handle:
                    for obj in rows_of_tenant(entity, tenant_id).iterator(chunk_size=1000):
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
                "kind": "full",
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
                "change_seq_from": 0,
                "change_seq_to": counter,
                "entities": entries,
                "totals": database_totals(tenant_id),
                "not_included": {
                    **{
                        f"{e.name}.{name}": reason
                        for e in ENTITIES
                        for name, reason in e.excluded.items()
                    },
                    **EXCLUDED_MODELS,
                },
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


# ---------------------------------------------------------------- validate


def _major(version):
    return str(version).split(".")[0]


def _minor_of(version):
    try:
        return int(str(version).split(".")[1])
    except (IndexError, ValueError):
        return 0


def _minor(manifest):
    return _minor_of(manifest.get("format_version"))


def read_package(source):
    """Open, check format and checksums, and return (manifest, {entity name: [records]}).
    Raises PackageError listing every problem found."""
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
                records[entity.name] = []  # added in a later format: none in this package
                continue
            if entry is None:
                problems.append(f"{entity.name}: missing from the manifest")
                continue
            if entry["file"] != entity.file:
                problems.append(f"{entity.name}: unexpected file name {entry['file']}")
                continue
            try:
                data = zf.read(entity.file)
            except KeyError:
                problems.append(f"{entity.file}: missing")
                continue
            if hashlib.sha256(data).hexdigest() != entry["sha256"]:
                problems.append(f"{entity.file}: checksum does not match")
                continue
            lines = [json.loads(line) for line in data.decode().splitlines() if line]
            if len(lines) != entry["count"]:
                problems.append(
                    f"{entity.file}: {len(lines)} records, manifest says {entry['count']}"
                )
            records[entity.name] = lines
        unknown = set(listed) - set(BY_NAME)
        if unknown:
            problems.append(f"Unknown kinds of record: {', '.join(sorted(unknown))}")
    if problems:
        raise PackageError("The package is damaged or incomplete.", problems)
    return manifest, records


def _relations(entity):
    """(field attname, related model label) for each foreign key in the exported fields."""
    model = model_of(entity)
    for name in entity.fields:
        field = model._meta.get_field(name)
        if isinstance(field, models.ForeignKey) and field.attname == name:
            yield name, field.related_model._meta.label


def _check_relations(manifest, records):
    by_model = {e.model: e for e in ENTITIES}
    ids = {e.model: {r["id"] for r in records[e.name]} for e in ENTITIES}
    problems = []
    for entity in ENTITIES:
        if entity.tenant_path == "tenant_id":
            wrong = sum(1 for r in records[entity.name] if r["tenant_id"] != manifest["tenant_id"])
            if wrong:
                problems.append(f"{entity.name}: {wrong} records belong to another business")
        for name, target in _relations(entity):
            if target not in by_model:
                continue  # platform data (permissions), checked at import
            missing = {
                r[name]
                for r in records[entity.name]
                if r[name] is not None and r[name] not in ids[target]
            }
            if missing:
                problems.append(
                    f"{entity.name}.{name}: {len(missing)} references to records not in the package"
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
    for expected, record in enumerate(
        sorted(records[entity.name], key=lambda r: r["seq"]), start=1
    ):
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
    checksums, counts, relationships, ledgers, the audit trail and totals all agree."""
    try:
        manifest, records = read_package(source)
    except PackageError as exc:
        return {"ok": False, "problems": exc.problems}
    problems = _check_relations(manifest, records)
    problems += _check_ledgers(records)
    problems += _check_audit_chain(records)
    totals = compute_totals(lambda name: iter(records[name]))
    current = _minor(manifest) >= _minor_of(FORMAT_VERSION)
    if compare_totals(totals, manifest.get("totals") or {}, where="in the files", complete=current):
        problems.append("Totals in the files do not match the manifest")
    return {
        "ok": not problems,
        "problems": problems,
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
    users = records["accounts.user"]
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


def import_package(source, using="default"):
    """Import a package into an installation that does not have this business yet, then
    reconcile. All or nothing: any problem rolls everything back. Returns the report."""
    from apps.accounts.models import User
    from apps.audit.models import AuditChainHead
    from apps.platform_core.models import ChangeCounter

    report = validate_package(source)
    if not report["ok"]:
        raise PackageError("The package did not pass validation.", report["problems"])
    manifest, records = read_package(source)
    problems = _preflight(manifest, records, using)
    if problems:
        raise PackageError("The package cannot be imported here.", problems)

    highest = 0
    # Every imported row belongs to the package's business: write in its scope, so
    # row-level security (step 8.2) accepts them.
    with tenant_context(manifest["tenant_id"]), transaction.atomic(using=using), _keep_timestamps():
        for entity in ENTITIES:
            model = model_of(entity)
            objs = []
            for record in records[entity.name]:
                kwargs = _instance_kwargs(entity, record)
                for attname, (exported, key_field) in entity.by_key.items():
                    related = model._meta.get_field(attname).related_model
                    kwargs[attname] = (
                        related.objects.using(using).get(**{key_field: record[exported]}).pk
                    )
                kwargs.update(entity.on_import)
                obj = model(**kwargs)
                if model is User:
                    obj.set_unusable_password()
                highest = max(highest, record.get("server_version") or 0, record.get("seq") or 0)
                objs.append(obj)
            model._base_manager.db_manager(using).bulk_create(objs, batch_size=500)

        events = sorted(records["audit.event"], key=lambda r: r["seq"])
        AuditChainHead.objects.using(using).create(
            tenant_id=manifest["tenant_id"],
            last_seq=events[-1]["seq"] if events else 0,
            last_hash=events[-1]["hash"] if events else audit.GENESIS_HASH,
        )
        counter, _ = ChangeCounter.objects.using(using).select_for_update().get_or_create(pk=1)
        if counter.value < max(highest, manifest["change_seq_to"]):
            counter.value = max(highest, manifest["change_seq_to"])
            counter.save(update_fields=["value"], using=using)

        result = reconcile(manifest, using)
        if not result["ok"]:
            raise PackageError("Reconciliation failed; nothing was imported.", result["problems"])
    return result


def reconcile(manifest, using="default"):
    """Compare the destination with the manifest: counts per kind of record, every total,
    and the audit trail."""
    tenant_id = manifest["tenant_id"]
    problems = []
    for entry in manifest["entities"]:
        entity = BY_NAME[entry["entity"]]
        count = rows_of_tenant(entity, tenant_id, using).count()
        if count != entry["count"]:
            problems.append(f"{entity.name}: {count} imported, {entry['count']} expected")
    totals = database_totals(tenant_id, using)
    problems += compare_totals(totals, manifest["totals"], where="here")
    intact, bad_seq = audit.verify_chain(tenant_id, using=using)
    if not intact:
        problems.append(f"audit trail broken at entry {bad_seq}")
    return {"ok": not problems, "problems": problems, "tenant_id": tenant_id, "totals": totals}


def package_bytes(tenant_id):
    """The package in memory (small businesses, tests)."""
    buffer = io.BytesIO()
    export_package(tenant_id, buffer)
    return buffer.getvalue()
