"""Provisioning and removal of dedicated installations (step 8.5, doc 24 §5.4, ADR-058), and
the spec of the shared cloud installed without Docker (`host_spec`, ADR-060).

The control centre never connects into a customer's stack. It hands staff a *spec*: a JSON
document with everything the VPS needs (names, the secrets from the vault, the first
licence). Staff pipe it over SSH to `deploy/provision.py` on the VPS, from this server, so
the secrets never land on a laptop:

    manage.py provisioning_spec kumasi-mart --staff ama | ssh vps-a sudo python3 \
        /srv/acpos/deploy/provision.py apply -

Every step needs the staff member's fresh authenticator code and is logged, without values.
Removal needs two people: one asks, a second confirms once the 90-day hold has ended.
"""

import secrets as random
from datetime import UTC

from django.conf import settings
from django.db import transaction
from django.utils import timezone

from cc.licensing import services as licensing
from cc.licensing.models import CheckInToken
from cc.registry.models import Installation, Vps
from cc.staff.services import use_fresh_code
from cc.stafflog.services import record
from cc.vault.models import Secret

from .models import Removal

SPEC_FORMAT = 1

# Vault name -> spec name. Each is made once, sealed, and reused on a re-run, so running
# provisioning again never changes a running installation's keys or passwords.
GENERATED = {
    Secret.Name.DJANGO_SECRET_KEY: "secret_key",
    Secret.Name.MFA_KEY: "mfa_key",
    Secret.Name.PAYMENTS_KEY: "payments_key",
    Secret.Name.DB_MIGRATE_PASSWORD: "db_migrate_password",
    Secret.Name.DB_RUNTIME_PASSWORD: "db_runtime_password",
    Secret.Name.OWNER_FIRST_PASSWORD: "owner_first_password",
    Secret.Name.BACKUP_PASSPHRASE: "backup_key",  # seals its backups (step 8.6)
}


# The shared cloud has no first owner (businesses sign up), so no first password.
HOST_SECRETS = [name for name in GENERATED if name != Secret.Name.OWNER_FIRST_PASSWORD]


class ProvisioningError(ValueError):
    pass


def _iso(moment):
    return moment.astimezone(UTC).strftime("%Y-%m-%dT%H:%M:%SZ")


def _check(user, perm, code):
    if not (user.is_active and user.has_perm(perm)):
        raise ProvisioningError("You aren't allowed to do this.")
    if not use_fresh_code(user, code):
        raise ProvisioningError("That code doesn't match, or it was already used.")


def _new_value(name):
    if name == Secret.Name.OWNER_FIRST_PASSWORD:
        # Read out to the owner, who changes it at first sign-in: no look-alike characters.
        alphabet = "abcdefghjkmnpqrstuvwxyz23456789"
        return "-".join("".join(random.choice(alphabet) for _ in range(5)) for _ in range(4))
    return random.token_urlsafe(48)


def ensure_secrets(installation, *, by, only=None):
    """The installation's secrets, made where missing. Returns {spec name: value}."""
    have = {s.name: s for s in Secret.objects.filter(installation=installation)}
    values, made = {}, []
    for name, key in GENERATED.items():
        if only is not None and name not in only:
            continue
        secret = have.get(name)
        if secret is None:
            secret = Secret(installation=installation, name=name)
            secret.set_value(_new_value(name))
            secret.save()
            made.append(name)
        values[key] = secret.value()
    # The check-in token: kept in the vault too, so a re-run hands over the same one. If it
    # was replaced since (manage.py installation_token), the vault copy no longer works and a
    # new one is made.
    sealed = have.get(Secret.Name.CHECK_IN_TOKEN)
    token = sealed.value() if sealed else ""
    if licensing.installation_for(token) != installation:
        token = licensing.new_token(installation, by=by)
        sealed = sealed or Secret(installation=installation, name=Secret.Name.CHECK_IN_TOKEN)
        sealed.set_value(token)
        sealed.save()
        made.append(Secret.Name.CHECK_IN_TOKEN)
    values["check_in_token"] = token
    if made:
        record(by, "secrets.generated", obj=installation, fields=sorted(made))
    return values


def _ready_to_provision(installation):
    if installation.deployment != Installation.Deployment.DEDICATED:
        raise ProvisioningError(f"{installation} is {installation.deployment}, not dedicated.")
    if installation.state not in (Installation.State.PLANNED, Installation.State.ACTIVE):
        raise ProvisioningError(f"{installation} is {installation.state}.")
    if installation.vps is None:
        raise ProvisioningError(f"Choose a VPS for {installation} first.")
    planned = installation.state == Installation.State.PLANNED
    if planned and installation.vps.state != Vps.State.READY:
        raise ProvisioningError(f"{installation.vps} is not taking new customers.")
    customer = installation.customer
    if not (customer.contact_email or customer.contact_phone):
        raise ProvisioningError(
            f"Enter {customer}'s email or phone first: the owner signs in with it."
        )
    if not settings.PUBLIC_URL.startswith("https://") and not settings.DEBUG:
        raise ProvisioningError("Set PUBLIC_URL (https) so the installation can check in.")


def provisioning_spec(installation, *, by, code, request=None):
    """Everything the VPS needs to set up (or re-run) one dedicated installation."""
    _ready_to_provision(installation)
    _check(by, "provisioning.provision_installation", code)
    with transaction.atomic():
        values = ensure_secrets(installation, by=by)
        try:
            licence = licensing.issue(installation, by=by, request=request)
        except licensing.LicenceError as exc:
            raise ProvisioningError(str(exc)) from None
    customer = installation.customer
    record(by, "provisioning.spec_issued", obj=installation, request=request)
    return {
        "format": SPEC_FORMAT,
        "kind": "provision",
        "issued_at": _iso(timezone.now()),
        "issued_by": by.get_username(),
        "installation": {
            "id": str(installation.installation_id),
            "slug": installation.slug,
            "domain": installation.domain,
            "deployment": installation.deployment,
            "plan": installation.plan,
            "version": installation.version,
        },
        "backend_image": f"{settings.BACKEND_IMAGE}:{installation.version}",
        "control_centre_url": settings.PUBLIC_URL,
        "owner": {
            "business": customer.name,
            "name": customer.contact_name or customer.name,
            "email": customer.contact_email,
            "phone": customer.contact_phone,
        },
        "secrets": values,
        "licence": licence.document,
    }


def host_spec(installation, *, by, code, request=None):
    """Everything deploy/host.py needs to set up (or re-run) the shared cloud on its server
    (ADR-060). No licence (the shared cloud reads plans from its own database) and no owner
    (businesses sign up)."""
    if installation.deployment != Installation.Deployment.SHARED:
        raise ProvisioningError(
            f"{installation} is {installation.deployment}: use provisioning_spec for it."
        )
    if installation.state not in (Installation.State.PLANNED, Installation.State.ACTIVE):
        raise ProvisioningError(f"{installation} is {installation.state}.")
    if installation.vps is None:
        raise ProvisioningError(f"Choose the server for {installation} first.")
    if not settings.PUBLIC_URL.startswith("https://") and not settings.DEBUG:
        raise ProvisioningError("Set PUBLIC_URL (https) so the installation can check in.")
    _check(by, "provisioning.provision_installation", code)
    with transaction.atomic():
        values = ensure_secrets(installation, by=by, only=HOST_SECRETS)
    record(by, "provisioning.host_spec_issued", obj=installation, request=request)
    return {
        "format": SPEC_FORMAT,
        "kind": "host",
        "issued_at": _iso(timezone.now()),
        "issued_by": by.get_username(),
        "installation": {
            "id": str(installation.installation_id),
            "slug": installation.slug,
            "domain": installation.domain,
            "deployment": installation.deployment,
            "plan": installation.plan,
            "version": installation.version,
        },
        "control_centre_url": settings.PUBLIC_URL,
        "secrets": values,
    }


# ---- Removal: two people --------------------------------------------------------------


def request_removal(installation, *, by, code, reason, request=None):
    if installation.state != Installation.State.LEAVING:
        raise ProvisioningError(
            f"{installation} is {installation.state}: mark it as leaving first (data is held "
            "for 90 days before it can be removed)."
        )
    if len(reason.strip()) < 10:
        raise ProvisioningError("Say why, in a sentence.")
    if installation.removals.filter(state__in=Removal.OPEN).exists():
        raise ProvisioningError(f"{installation} already has a removal request.")
    _check(by, "provisioning.request_removal", code)
    removal = Removal.objects.create(installation=installation, requested_by=by, reason=reason)
    record(by, "removal.requested", obj=installation, reason=reason, request=request)
    return removal


def confirm_removal(removal, *, by, code, request=None):
    installation = removal.installation
    if removal.state != Removal.State.REQUESTED:
        raise ProvisioningError(f"This request is {removal.state}.")
    if by.pk == removal.requested_by_id:
        raise ProvisioningError("A second person must confirm: not the one who asked.")
    if installation.state != Installation.State.LEAVING:
        raise ProvisioningError(f"{installation} is {installation.state} now: cancel the request.")
    today = timezone.localdate()
    if installation.hold_until is None or today <= installation.hold_until:
        raise ProvisioningError(f"{installation}'s data is held until {installation.hold_until}.")
    _check(by, "provisioning.confirm_removal", code)
    removal.state, removal.confirmed_by, removal.confirmed_at = (
        Removal.State.CONFIRMED,
        by,
        timezone.now(),
    )
    removal.save(update_fields=["state", "confirmed_by", "confirmed_at"])
    record(by, "removal.confirmed", obj=installation, request=request)
    return removal


def removal_spec(removal, *, by, code, request=None):
    """What `provision.py remove` needs. Only for a confirmed request; holds no secrets."""
    if removal.state != Removal.State.CONFIRMED:
        raise ProvisioningError(f"This request is {removal.state}: it needs confirming first.")
    _check(by, "provisioning.confirm_removal", code)
    installation = removal.installation
    record(by, "removal.spec_issued", obj=installation, request=request)
    return {
        "format": SPEC_FORMAT,
        "kind": "remove",
        "issued_at": _iso(timezone.now()),
        "issued_by": by.get_username(),
        "removal_id": removal.pk,
        "installation": {
            "id": str(installation.installation_id),
            "slug": installation.slug,
            "domain": installation.domain,
        },
    }


@transaction.atomic
def finish_removal(removal, *, by, code, note="", request=None):
    """After `provision.py remove` has run: mark the installation removed and destroy its
    secrets and check-in token. Its licences, check-ins and the staff log stay."""
    removal = Removal.objects.select_for_update().get(pk=removal.pk)
    if removal.state != Removal.State.CONFIRMED:
        raise ProvisioningError(f"This request is {removal.state}.")
    _check(by, "provisioning.confirm_removal", code)
    installation = removal.installation
    names = sorted(Secret.objects.filter(installation=installation).values_list("name", flat=True))
    Secret.objects.filter(installation=installation).delete()
    CheckInToken.objects.filter(installation=installation).delete()
    # Straight to the database: "removed" is never a manual move (Installation.MANUAL_MOVES).
    Installation.objects.filter(pk=installation.pk).update(
        state=Installation.State.REMOVED, updated_at=timezone.now()
    )
    removal.state, removal.closed_by, removal.closed_at, removal.close_note = (
        Removal.State.DONE,
        by,
        timezone.now(),
        note,
    )
    removal.save(update_fields=["state", "closed_by", "closed_at", "close_note"])
    record(by, "removal.finished", obj=installation, fields=names, reason=note, request=request)
    return removal


def cancel_removal(removal, *, by, reason, request=None):
    if removal.state not in Removal.OPEN:
        raise ProvisioningError(f"This request is {removal.state}.")
    if not (by.has_perm("provisioning.request_removal") and by.is_active):
        raise ProvisioningError("You aren't allowed to do this.")
    removal.state, removal.closed_by, removal.closed_at, removal.close_note = (
        Removal.State.CANCELLED,
        by,
        timezone.now(),
        reason,
    )
    removal.save(update_fields=["state", "closed_by", "closed_at", "close_note"])
    record(by, "removal.cancelled", obj=removal.installation, reason=reason, request=request)
    return removal
