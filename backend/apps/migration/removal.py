"""Taking a business off an installation (step 9.5, doc 25 §5.2, D9-6).

It is the one thing here that deletes ledgers and the audit trail, so it is refused unless
the business's home is somewhere else:

- `remove_business`: the old copy, 30 days or more after `mark_moved`; or an import where
  nobody has ever signed in (a rehearsal, or a move called off).
- `take_back`: a move undone. The old copy is replaced, in one transaction, by a full
  package taken from the server the business moved to.

Everything with the business's id goes, whatever the module, and the people who belong to no
other business. All or nothing, as the database's owner (the migration role).
"""

from datetime import timedelta

from django.apps import apps
from django.db import connections, models, transaction
from django.utils import timezone
from django.utils.dateparse import parse_datetime

from apps.accounts.models import DeviceToken, Membership, User
from apps.organisations.models import Tenant
from apps.platform_core.context import platform_scope, tenant_context
from apps.platform_core.db import append_only_triggers_present, can_remove, removing_business
from apps.sync.models import HeldEvent

from . import package
from .models import Arrival
from .package import PackageError

RETENTION_DAYS = 30


class RemovalRefused(ValueError):
    pass


def tenant_models():
    """Every model whose rows belong to one business, found from the models themselves: a
    table added later is removed too, whether or not it travels in a package."""
    return [
        model
        for model in apps.get_models(include_auto_created=True)
        if not model._meta.proxy
        and any(f.attname == "tenant_id" for f in model._meta.local_concrete_fields)
    ]


def child_models(owners):
    """[(model, field)] for rows that have no business column of their own and hang off one
    that does (a role's permissions)."""
    return [
        (model, field)
        for model in apps.get_models(include_auto_created=True)
        if model not in owners and model not in (Tenant, User) and not model._meta.proxy
        for field in model._meta.local_concrete_fields
        if field.is_relation and field.related_model in owners
    ]


def _business(tenant_id, confirm):
    tenant = Tenant.objects.filter(pk=tenant_id).first()
    if tenant is None:
        raise RemovalRefused("There is no such business here.")
    if confirm is not None and confirm != tenant.name:
        raise RemovalRefused(f'To confirm, give the business\'s name exactly: "{tenant.name}".')
    return tenant


def _why_removable(tenant):
    with tenant_context(tenant.pk):
        arrival = Arrival.objects.filter(tenant_id=tenant.pk).first()
        if arrival is not None and arrival.finished_at is None:
            return "an import that was never finished"
        # Handed over, but the move was called off before anyone signed in: nothing can
        # have been done here. Every sign-in leaves a token behind, and none is deleted.
        if arrival is not None and not tenant.moved_to and not DeviceToken.objects.exists():
            return "an import nobody ever signed in to"
        if not tenant.moved_to:
            raise RemovalRefused("This business lives here. Nothing changed.")
        if tenant.status != Tenant.Status.WRITE_FROZEN:
            raise RemovalRefused("This business is not frozen. Nothing changed.")
        due = tenant.moved_at + timedelta(days=RETENTION_DAYS)
        if timezone.now() < due:
            raise RemovalRefused(
                f"The old copy is kept for {RETENTION_DAYS} days after the move: until "
                f"{due:%d %b %Y %H:%M} UTC. Nothing changed."
            )
    _nothing_left_behind(tenant)
    return f"moved to {tenant.moved_to}"


def _nothing_left_behind(tenant):
    """Tills can still send here after the move. Refuse while something they sent is newer
    than the last export, because deleting this copy would lose it."""
    with tenant_context(tenant.pk):
        waiting = HeldEvent.objects.filter(applied_at__isnull=True)
        if tenant.held_exported_at:
            waiting = waiting.filter(received_at__gt=tenant.held_exported_at)
        if count := waiting.count():
            raise RemovalRefused(
                f"{count} records arrived from tills and have not been exported. "
                "Run export_business --held-only here and apply_held there first. "
                "Nothing changed."
            )


def _erase(tenant_id, using="default"):
    """Delete the business's rows. Returns {table: rows}. The caller holds the transaction.
    Foreign keys are checked at commit, so the order of the tables doesn't matter."""
    connection = connections[using]
    found = tenant_models()
    tables = [m._meta.db_table for m in found]
    if not can_remove(connection, tables):
        raise RemovalRefused(
            "This needs the database's owner. On the shared cloud use host.py manage "
            "--as-owner; elsewhere, the database role that runs migrations."
        )
    append_only = [t for t in tables if append_only_triggers_present(connection, t)]
    removed = {}
    with platform_scope(), removing_business(connection, tenant_id, append_only):
        members = set(
            Membership.all_tenants.filter(tenant_id=tenant_id).values_list("user_id", flat=True)
        )
        shared = set(
            Membership.all_tenants.filter(user_id__in=members)
            .exclude(tenant_id=tenant_id)
            .values_list("user_id", flat=True)
        )

        def delete(model, **where):
            if count := models.QuerySet(model, using=using).filter(**where)._raw_delete(using):
                table = model._meta.db_table
                removed[table] = removed.get(table, 0) + count

        # Rows that hang off the business's rows first, while they can still be found.
        for model, field in child_models(found):
            owners = models.QuerySet(field.related_model, using=using)
            delete(model, **{f"{field.attname}__in": owners.filter(tenant_id=tenant_id)})
        for model in found:
            delete(model, tenant_id=tenant_id)
        for user in User.objects.filter(pk__in=members - shared, is_platform_staff=False):
            user.delete()
            removed[User._meta.db_table] = removed.get(User._meta.db_table, 0) + 1
        models.QuerySet(Tenant, using=using).filter(pk=tenant_id)._raw_delete(using)
        removed[Tenant._meta.db_table] = 1
    return dict(sorted(removed.items()))


def remove_business(tenant_id, *, confirm=None, dry_run=False):
    """Remove the business. A dry run counts the same rows and keeps them."""
    if confirm is None and not dry_run:
        raise RemovalRefused("Give the business's name with --confirm.")
    with transaction.atomic():
        with platform_scope():
            tenant = _business(tenant_id, confirm)
        reason = _why_removable(tenant)
        removed = _erase(tenant.pk)
        if dry_run:
            transaction.set_rollback(True)
    return {"business": tenant.name, "reason": reason, "removed": removed, "dry_run": dry_run}


def take_back(path, *, confirm=None, dry_run=False, explanations=None):
    """Undo a move, on the server the business left: replace the old copy with a full
    package from the server it went to, frozen there. `finish_move` then opens it."""
    if confirm is None and not dry_run:
        raise RemovalRefused("Give the business's name with --confirm.")
    report = package.validate_package(path)
    if not report["ok"]:
        raise PackageError("The package did not pass validation.", report["problems"])
    with package.open_package(path) as (manifest, records):
        kind = manifest.get("kind", "full")
        status = next(iter(records["organisations.tenant"]), {}).get("status")
    if kind != "full":
        raise RemovalRefused("Going back needs a full package, not a delta.")
    if status != Tenant.Status.WRITE_FROZEN:
        raise RemovalRefused(
            "Freeze the business on the server it moved to first, then export it again: "
            "anything sold there after this package would be lost."
        )
    tenant_id = manifest["tenant_id"]
    with transaction.atomic():
        with platform_scope():
            tenant = _business(tenant_id, confirm)
        if not tenant.moved_to:
            raise RemovalRefused("This business has not moved from here. Nothing changed.")
        if parse_datetime(manifest["exported_at"]) <= tenant.moved_at:
            raise RemovalRefused(
                "This package is older than the move. Export the business from the server "
                "it moved to."
            )
        _nothing_left_behind(tenant)
        removed = _erase(tenant.pk)
        imported = package.import_package(path, explanations=explanations)
        if dry_run:
            transaction.set_rollback(True)
    return {
        "tenant_id": tenant_id,
        "business": tenant.name,
        "removed": removed,
        "imported": imported,
        "dry_run": dry_run,
    }
