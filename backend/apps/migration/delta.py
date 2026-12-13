"""Applying a delta onto a business imported earlier (step 9.2).

All or nothing, and safe to run again. Records are matched by id: new ones are added, changed
ones updated, and the few kinds that can be deleted are replaced as a set. Ledger records
(stock, money, audit) are only ever added: one that differs from the source stops the apply.
Afterwards the whole business must add up to what the delta says the source held.
"""

from itertools import batched

from django.db import IntegrityError, connections, models, transaction

from apps.platform_core.context import tenant_context
from apps.platform_core.models import AppendOnlyModel

from . import package, report
from .arrival import chain_head, record_package
from .entities import BY_NAME, ENTITIES
from .models import Arrival, MoveReport
from .package import IMPORT_BATCH, PackageError

_LEDGER_CHECKS = (
    "customers.customer",
    "customers.ledger_entry",
    "purchasing.supplier",
    "purchasing.ledger_entry",
    "inventory.stock_movement",
    "inventory.stock_level",
)


def _append_only(entity):
    return entity.name == "audit.event" or issubclass(package.model_of(entity), AppendOnlyModel)


def _fits(arrival, manifest):
    """Why this delta cannot follow what was applied here, or None."""
    if arrival.finished_at:
        return "The move is finished: the business lives here now, so no delta is applied."
    applied = arrival.packages
    if manifest["base"]["migration_id"] not in {p["migration_id"] for p in applied}:
        return "This delta follows a package that was not applied here."
    last = applied[-1]
    if (manifest["change_seq_to"], manifest["exported_at"]) < (
        last["change_seq_to"],
        last["exported_at"],
    ):
        return "A newer package was already applied here: this delta is out of date."
    return None


def _check_people(records, tenant_id, using):
    """User accounts are shared by every business on an installation: a delta may add people
    and update this business's own, never touch anyone else's account."""
    from apps.accounts.models import Membership, User

    users = list(records["accounts.user"])
    ids = [u["id"] for u in users]
    members = {
        str(i)
        for i in Membership.all_tenants.using(using)
        .filter(tenant_id=tenant_id)
        .values_list("user_id", flat=True)
    }
    here = {
        str(i) for i in User.objects.using(using).filter(pk__in=ids).values_list("pk", flat=True)
    }
    others = (
        User.objects.using(using)
        .filter(
            models.Q(email__in=[u["email"] for u in users if u["email"]])
            | models.Q(phone__in=[u["phone"] for u in users if u["phone"]])
        )
        .exclude(pk__in=ids)
    )
    count = len(here - members) + others.count()
    return [f"{count} people already have an account here (same id, email or phone)."] * bool(count)


def _check_platform_data(records, using):
    from apps.access_control.models import Permission
    from apps.subscriptions.models import Plan

    problems = []
    for label, model, wanted in (
        (
            "permissions",
            Permission,
            {r["permission_id"] for r in records["access_control.role_permission"]},
        ),
        ("plans", Plan, {r["plan_code"] for r in records["subscriptions.tenant_subscription"]}),
    ):
        known = set(
            model.objects.using(using).filter(code__in=wanted).values_list("code", flat=True)
        )
        if wanted - known:
            problems.append(f"Unknown {label}: {', '.join(sorted(wanted - known))}")
    return problems


def _remove_gone(records, tenant_id, using):
    """Delete what the source deleted, children first. Returns {entity: count}."""
    removed = {}
    for entity in reversed(ENTITIES):
        if not entity.whole:
            continue
        kept = {str(r["id"]) for r in records[entity.name]}
        here = package.rows_of_tenant(entity, tenant_id, using).values_list("pk", flat=True)
        gone = [pk for pk in here if str(pk) not in kept]
        if gone:
            manager = package.model_of(entity)._base_manager.db_manager(using)
            manager.filter(pk__in=gone).delete()
            removed[entity.name] = len(gone)
    return removed


def _upsert(entity, records, tenant_id, using, resolve):
    """Add the new records and update the changed ones. Returns (added, updated, highest
    change number)."""
    from apps.accounts.models import User

    model = package.model_of(entity)
    manager = model._base_manager.db_manager(using)
    added = updated = highest = 0
    for batch in batched(records[entity.name], IMPORT_BATCH):
        incoming = [package._record_values(entity, r, resolve) for r in batch]
        # Looked up within this business: an id that belongs to another is never updated
        # (adding it then fails, and nothing is applied).
        here = {
            obj.pk: obj
            for obj in package.rows_of_tenant(entity, tenant_id, using).filter(
                pk__in=[values["id"] for values in incoming]
            )
        }
        new, changed, fields = [], [], set()
        for record, values in zip(batch, incoming, strict=True):
            highest = max(highest, record.get("server_version") or 0, record.get("seq") or 0)
            old = here.get(values["id"])
            if old is None:
                obj = model(**values)
                if model is User:
                    obj.set_unusable_password()
                new.append(obj)
                continue
            differ = [n for n, v in values.items() if n != "id" and getattr(old, n) != v]
            if differ:
                for name in differ:
                    setattr(old, name, values[name])
                changed.append(old)
                fields.update(differ)
        if changed:
            if _append_only(entity):
                raise PackageError(
                    f"{entity.name}: {len(changed)} records here differ from the source. Ledger "
                    "records are never rewritten."
                )
            manager.bulk_update(changed, sorted(fields), batch_size=500)
        if new:
            manager.bulk_create(new, batch_size=500)
        added += len(new)
        updated += len(changed)
    return added, updated, highest


def _check_ledgers(tenant_id, using):
    rows = {
        name: package.rows_of_tenant(BY_NAME[name], tenant_id, using)
        .values(*BY_NAME[name].fields)
        .iterator()
        for name in _LEDGER_CHECKS
    }
    return package._check_ledgers(rows)


def apply_delta(source, using="default", *, dry_run=False, explanations=None):
    """Apply a delta package here and reconcile the whole business. Returns a report. A
    delta already applied is left alone. A dry run does all of it and keeps nothing."""
    from apps.audit.models import AuditChainHead, AuditEvent

    checked = package.validate_package(source)
    if not checked["ok"]:
        raise PackageError("The package did not pass validation.", checked["problems"])
    if checked["kind"] != "delta":
        raise PackageError("This is a whole business, not a delta: use import_package.")
    with package.open_package(source) as (manifest, records):
        tenant_id = manifest["tenant_id"]
        try:
            with (
                tenant_context(tenant_id),
                transaction.atomic(using=using),
                package._keep_timestamps(),
            ):
                arrival = (
                    Arrival.objects.using(using)
                    .select_for_update()
                    .filter(tenant_id=tenant_id)
                    .first()
                )
                if arrival is None:
                    raise PackageError(
                        "This business was not imported here: import the whole package first."
                    )
                if manifest["migration_id"] in {p["migration_id"] for p in arrival.packages}:
                    kept = MoveReport.objects.using(using).filter(
                        tenant_id=tenant_id, migration_id=manifest["migration_id"]
                    )
                    return {
                        "report": kept.values_list("data", flat=True).first(),
                        "ok": True,
                        "already_applied": True,
                        "tenant_id": tenant_id,
                        "dry_run": dry_run,
                    }
                reason = _fits(arrival, manifest)
                if reason:
                    raise PackageError(reason)
                if chain_head(tenant_id, using) != (arrival.audit_seq, arrival.audit_hash):
                    raise PackageError(
                        "This business has been used here since the last package, so the "
                        "source's changes would collide with what was done."
                    )
                problems = _check_platform_data(records, using)
                problems += _check_people(records, tenant_id, using)
                if problems:
                    raise PackageError("The delta cannot be applied here.", problems)

                removed = _remove_gone(records, tenant_id, using)
                resolve = package._resolver(using)
                added, updated, highest = {}, {}, 0
                for entity in ENTITIES:
                    new, changed, top = _upsert(entity, records, tenant_id, using, resolve)
                    highest = max(highest, top)
                    if new:
                        added[entity.name] = new
                    if changed:
                        updated[entity.name] = changed

                last = (
                    AuditEvent.all_tenants.db_manager(using)
                    .filter(tenant_id=tenant_id)
                    .order_by("-seq")
                    .first()
                )
                if last:
                    AuditChainHead.objects.using(using).filter(tenant_id=tenant_id).update(
                        last_seq=last.seq, last_hash=last.hash
                    )
                package._raise_change_counter(manifest, highest, using)
                # Every link must point at something, also in a dry run, which never
                # commits and so would not otherwise be checked.
                connections[using].check_constraints()
                result = package.reconcile(manifest, using)
                for problem in _check_ledgers(tenant_id, using):
                    result["problems"].append(problem)
                    result["differences"].append(
                        report.difference("ledger", problem, problem, "matching")
                    )
                data = package.judged_report(manifest, source, result, explanations, using)
                if not data["passed"]:
                    raise package.failed(
                        "Reconciliation failed; nothing was applied.", result, data
                    )
                record_package(manifest, using)
                report.save(data, using=using)
                if dry_run:
                    transaction.set_rollback(True, using=using)
        except IntegrityError as exc:
            raise PackageError(f"The delta clashes with what is here: {exc}") from exc
    return {
        "ok": True,
        "already_applied": False,
        "tenant_id": tenant_id,
        "added": added,
        "updated": updated,
        "removed": removed,
        "totals": result["totals"],
        "report": data,
        "dry_run": dry_run,
    }
