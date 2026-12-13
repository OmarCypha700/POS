"""Freezing a business for a move, and calling the move off (step 9.3, doc 25 §5.2–5.3).

Run on the server the business is leaving. While it is frozen nothing in the business
changes: the app is read-only and what tills send is held, not applied. Freezing waits for
every change already under way, so an export made after it has everything.
"""

from urllib.parse import urlsplit

from django.db import transaction
from django.utils import timezone

from apps.audit import services as audit
from apps.organisations.models import Tenant
from apps.platform_core.context import platform_scope, tenant_context
from apps.sync import services as sync

from . import report
from .models import Arrival
from .package import PackageError, compare_totals, database_totals


def _locked(tenant_id):
    """The business's row, held against every write that is under way or about to start.
    (`no_key` still lets rows that merely point at the business be added elsewhere.)"""
    tenant = Tenant.objects.select_for_update(no_key=True).filter(pk=tenant_id).first()
    if tenant is None:
        raise PackageError("There is no such business here.")
    return tenant


def freeze(tenant_id, *, dry_run=False):
    """Make the business read-only. Returns its name."""
    with tenant_context(tenant_id), transaction.atomic():
        tenant = _locked(tenant_id)
        if tenant.status == Tenant.Status.WRITE_FROZEN:
            raise PackageError("The business is already frozen. Nothing changed.")
        if tenant.status != Tenant.Status.ACTIVE:
            raise PackageError(f"Only an active business can be moved (it is {tenant.status}).")
        tenant.status = Tenant.Status.WRITE_FROZEN
        tenant.save(update_fields=["status", "updated_at"])
        audit.record(action="business.frozen", target_type="tenant", target_id=tenant.pk)
        if dry_run:
            transaction.set_rollback(True)
    return tenant.name


LOOPBACK = {"localhost", "127.0.0.1", "::1"}


def new_address(text):
    """An address as typed, as its origin ("https://pos.example.com"). Tills are sent there,
    so it is checked as the desktop app checks a server's address: https (plain http only to
    this computer), and nothing after the address."""
    raw = str(text or "").strip()
    if "://" not in raw:
        raw = f"https://{raw}"
    try:
        url = urlsplit(raw)
        host, _port = url.hostname, url.port  # reading the port checks it
    except ValueError as exc:
        raise PackageError("That address isn't valid.") from exc
    if not host or url.username or url.password or any(c.isspace() for c in raw):
        raise PackageError("Give the address alone, such as https://pos.example.com.")
    if url.path not in ("", "/") or url.query or url.fragment:
        raise PackageError("Give only the address, without a page after it.")
    if url.scheme != "https" and not (url.scheme == "http" and host in LOOPBACK):
        raise PackageError("The new address must use https.")
    return f"{url.scheme}://{url.netloc.lower()}"


def mark_moved(tenant_id, address, *, dry_run=False):
    """The switch (doc 25 §5.2): from now on this server tells the business's tills where to
    go. It stays read-only and goes on holding what they send. Running it again corrects the
    address."""
    origin = new_address(address)
    with tenant_context(tenant_id), transaction.atomic():
        tenant = _locked(tenant_id)
        if tenant.status != Tenant.Status.WRITE_FROZEN:
            raise PackageError("Freeze the business first (freeze_business). Nothing changed.")
        if Arrival.objects.filter(tenant_id=tenant_id, finished_at__isnull=True).exists():
            raise PackageError("This business is arriving here, not leaving.")
        before = tenant.moved_to
        tenant.moved_to, tenant.moved_at = origin, tenant.moved_at or timezone.now()
        tenant.save(update_fields=["moved_to", "moved_at", "updated_at"])
        audit.record(
            action="business.moved",
            target_type="tenant",
            target_id=tenant.pk,
            before={"moved_to": before},
            after={"moved_to": origin},
        )
        if dry_run:
            transaction.set_rollback(True)
    return {"business": tenant.name, "moved_to": origin}


def unfreeze(tenant_id, *, dry_run=False):
    """Call the move off: open the business again and apply what tills sent meanwhile.
    All in one transaction, so nothing new arrives in between. Returns a summary."""
    with tenant_context(tenant_id), transaction.atomic():
        tenant = _locked(tenant_id)
        if tenant.status != Tenant.Status.WRITE_FROZEN:
            raise PackageError("The business is not frozen. Nothing changed.")
        if tenant.moved_to:
            # Its tills have been told to go: opening it here would give it two homes.
            raise PackageError(f"This business has moved to {tenant.moved_to}. Nothing changed.")
        if Arrival.objects.filter(tenant_id=tenant_id, finished_at__isnull=True).exists():
            raise PackageError(
                "This business is arriving here: use finish_move, not unfreeze, or it would "
                "differ from the server it is coming from."
            )
        tenant.status = Tenant.Status.ACTIVE
        tenant.save(update_fields=["status", "updated_at"])
        audit.record(action="business.unfrozen", target_type="tenant", target_id=tenant.pk)
        held, refused = sync.apply_held()
        if dry_run:
            transaction.set_rollback(True)
    return {"business": tenant.name, "held": held, "held_refused": refused}


def keep_report(tenant_id, data):
    """Keep the new server's report on the server the business left (step 9.6), after
    checking it against this server's own books: the business is frozen, so every total in
    the report must still be what is here."""
    if data.get("format") != report.FORMAT or data.get("tenant_id") != str(tenant_id):
        raise PackageError("That is not a move report of this business.")
    if not data.get("passed"):
        raise PackageError("That move did not pass: the report is not kept as the record of it.")
    with tenant_context(tenant_id), transaction.atomic():
        tenant = Tenant.objects.get(pk=tenant_id)
        if tenant.status != Tenant.Status.WRITE_FROZEN:
            raise PackageError("Freeze the business first: it has changed since, or could.")
        # Explained differences aren't money: those totals are not compared again.
        explained = {d["key"] for d in data["differences"] if d["check"] == "total"}
        reported = {k: v for k, v in data["totals"]["package"].items() if k not in explained}
        here = {k: v for k, v in database_totals(tenant_id).items() if k not in explained}
        problems = compare_totals(here, reported, where="here", complete=True)
        if problems:
            raise PackageError("The report does not match this server's records.", problems)
        report.save(data, side="source")


def note_held_exported(tenant_id, when):
    """What the tills had sent by `when` has been taken off this server (step 9.5): the old
    copy is not removed while anything arrived later."""
    with platform_scope():
        Tenant.objects.filter(pk=tenant_id).update(held_exported_at=when)
