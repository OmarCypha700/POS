"""Authentication, device registration and staff membership commands (ADR-035)."""

import hashlib
import secrets

from django.conf import settings
from django.contrib.auth.hashers import make_password
from django.db import transaction
from django.utils import timezone
from rest_framework import status

from apps.audit import services as audit
from apps.organisations import selectors as org_selectors
from apps.organisations import services as org_services
from apps.organisations.models import Tenant
from apps.platform_core.context import platform_scope, tenant_context
from apps.platform_core.errors import ConflictError, DomainError, PermissionDeniedError
from apps.platform_core.ids import uuid7
from apps.subscriptions import services as subscriptions

from .models import Device, DeviceToken, Membership, User, normalize_email, normalize_phone


class AuthError(DomainError):
    status_code = status.HTTP_401_UNAUTHORIZED
    code = "invalid_credentials"
    title = "Authentication failed"


# ---------------------------------------------------------------- tokens


def hash_token(raw):
    return hashlib.sha256(raw.encode()).hexdigest()


def _new_raw_token(kind):
    return f"acp_{kind[0]}_{secrets.token_urlsafe(32)}"


def issue_tokens(*, device, membership, family_id=None):
    family_id = family_id or uuid7()
    now = timezone.now()
    result = {}
    for kind, ttl in (
        (DeviceToken.Kind.ACCESS, settings.ACCESS_TOKEN_TTL),
        (DeviceToken.Kind.REFRESH, settings.REFRESH_TOKEN_TTL),
    ):
        raw = _new_raw_token(kind)
        DeviceToken.objects.create(
            tenant_id=membership.tenant_id,
            device=device,
            membership=membership,
            kind=kind,
            token_hash=hash_token(raw),
            family_id=family_id,
            expires_at=now + ttl,
        )
        result[f"{kind}_token"] = raw
        result[f"{kind}_expires_at"] = now + ttl
    result.update(device_id=device.id, membership_id=membership.id, tenant_id=membership.tenant_id)
    return result


def revoke_family(family_id):
    DeviceToken.objects.filter(family_id=family_id, revoked_at__isnull=True).update(
        revoked_at=timezone.now()
    )


def _tenant_usable(tenant_id):
    tenant = org_services.get_tenant(tenant_id)
    return tenant.status in (Tenant.Status.ACTIVE, Tenant.Status.WRITE_FROZEN)


def resolve_access_token(raw):
    """Return the active access DeviceToken for a raw bearer token, or None."""
    token = (
        DeviceToken.objects.select_related("device", "membership", "membership__user")
        .filter(token_hash=hash_token(raw), kind=DeviceToken.Kind.ACCESS)
        .first()
    )
    if token is None or token.revoked_at or token.expires_at <= timezone.now():
        return None
    if (
        token.device.status != Device.Status.ACTIVE
        or not token.membership.is_active
        or not token.membership.user.is_active
        or not _tenant_usable(token.tenant_id)
    ):
        return None
    return token


def refresh(raw_refresh):
    """Rotate a refresh token.

    Failures that revoke a session must persist even though an error is returned, so the
    revocation commits in its own transaction and the error is raised only afterwards. The
    calling view must not wrap this in a request transaction (RefreshView opts out).
    """
    with transaction.atomic():
        token = (
            DeviceToken.objects.select_for_update()
            .select_related("device", "membership", "membership__user")
            .filter(token_hash=hash_token(raw_refresh), kind=DeviceToken.Kind.REFRESH)
            .first()
        )
        if token is None:
            error = AuthError("Invalid refresh token.")
        elif token.used_at or token.revoked_at:
            # A refresh token presented twice may have been stolen: end the whole session.
            revoke_family(token.family_id)
            with tenant_context(token.tenant_id):
                audit.record(
                    action="auth.refresh_reuse_detected",
                    target_type="device",
                    target_id=token.device_id,
                    actor=token.membership_id,
                    device=token.device_id,
                )
            error = AuthError("Refresh token already used; session revoked.", code="token_reused")
        elif token.expires_at <= timezone.now():
            error = AuthError("Refresh token expired.", code="token_expired")
        elif (
            token.device.status != Device.Status.ACTIVE
            or not token.membership.is_active
            or not token.membership.user.is_active
            or not _tenant_usable(token.tenant_id)
        ):
            revoke_family(token.family_id)
            error = AuthError("Session is no longer valid.", code="session_invalid")
        else:
            token.used_at = timezone.now()
            token.save(update_fields=["used_at"])
            DeviceToken.objects.filter(
                family_id=token.family_id, kind=DeviceToken.Kind.ACCESS, revoked_at__isnull=True
            ).update(revoked_at=timezone.now())
            return issue_tokens(
                device=token.device, membership=token.membership, family_id=token.family_id
            )
    raise error


def logout(access_token):
    revoke_family(access_token.family_id)


# ---------------------------------------------------------------- users and login


def find_user(identifier):
    identifier = (identifier or "").strip()
    if "@" in identifier:
        return User.objects.filter(email=normalize_email(identifier)).first()
    return User.objects.filter(phone=normalize_phone(identifier)).first()


_DUMMY_HASH = None


def authenticate_credentials(identifier, password):
    global _DUMMY_HASH
    user = find_user(identifier)
    if user is None:
        # Spend comparable time so response timing does not reveal which accounts exist.
        _DUMMY_HASH = _DUMMY_HASH or make_password("dummy-password-for-timing")
        User(password=_DUMMY_HASH).check_password(password)
        raise AuthError("Incorrect sign-in details.")
    if not user.check_password(password) or not user.is_active:
        raise AuthError("Incorrect sign-in details.")
    return user


def active_memberships(user):
    with platform_scope():
        return list(
            Membership.objects.filter(user=user, status=Membership.Status.ACTIVE)
            .select_related("organisation")
            .order_by("created_at")
        )


def choose_membership(user, organisation_id=None):
    memberships = [m for m in active_memberships(user) if _tenant_usable(m.tenant_id)]
    if organisation_id:
        memberships = [m for m in memberships if str(m.organisation_id) == str(organisation_id)]
    if not memberships:
        raise AuthError("Incorrect sign-in details.")
    if len(memberships) > 1:
        raise ConflictError(
            "This account belongs to several businesses; choose one.",
            code="organisation_required",
            extra={
                "organisations": [
                    {"id": str(m.organisation_id), "name": str(m.organisation)} for m in memberships
                ]
            },
        )
    return memberships[0]


# ---------------------------------------------------------------- devices


@transaction.atomic
def register_device(
    *, membership, installation_id, platform, label="", register_id=None, app_version=""
):
    """Register (or recognise) the device a member is signing in on. Tenant context must
    already be set to the membership's tenant."""
    register = None
    if register_id:
        register = org_selectors.get_register(register_id)
        if register is None:
            raise DomainError("Unknown register.", code="unknown_register")
    device = Device.objects.select_for_update().filter(installation_id=installation_id).first()
    if device is not None:
        if device.status == Device.Status.REVOKED:
            raise PermissionDeniedError("This device has been revoked.", code="device_revoked")
        changes = {"last_seen_at": timezone.now(), "app_version": app_version or device.app_version}
        if register is not None:
            changes["register"] = register
        for field, value in changes.items():
            setattr(device, field, value)
        device.save()
        return device

    subscriptions.check_limit(
        "limits.devices", Device.objects.filter(status=Device.Status.ACTIVE).count()
    )
    device = Device.objects.create(
        installation_id=installation_id,
        register=register,
        platform=platform,
        label=label,
        app_version=app_version,
        registered_by=membership,
        last_seen_at=timezone.now(),
    )
    audit.record(
        action="device.registered",
        target_type="device",
        target_id=device.id,
        actor=membership,
        device=device,
        branch=register.branch_id if register else None,
        after=audit.snapshot(device, ["installation_id", "platform", "label", "register_id"]),
    )
    return device


@transaction.atomic
def login(*, identifier, password, device, organisation_id=None):
    user = authenticate_credentials(identifier, password)
    membership = choose_membership(user, organisation_id)
    with tenant_context(membership.tenant_id):
        dev = register_device(membership=membership, **device)
        user.last_login = timezone.now()
        user.save(update_fields=["last_login"])
        return issue_tokens(device=dev, membership=membership)


@transaction.atomic
def assign_register(device, *, register, actor):
    """Make `device` the till for `register`. The caller checks the actor may sell there."""
    before = {"register_id": str(device.register_id) if device.register_id else None}
    device.register = register
    device.save(update_fields=["register", "updated_at"])
    audit.record(
        action="device.register_assigned",
        target_type="device",
        target_id=device.id,
        actor=actor,
        device=device,
        branch=register.branch_id,
        before=before,
        after={"register_id": str(register.id)},
    )
    return device


@transaction.atomic
def revoke_device(device, *, actor):
    device.status = Device.Status.REVOKED
    device.revoked_at = timezone.now()
    device.save(update_fields=["status", "revoked_at", "updated_at"])
    DeviceToken.objects.filter(device=device, revoked_at__isnull=True).update(
        revoked_at=timezone.now()
    )
    audit.record(
        action="device.revoked",
        target_type="device",
        target_id=device.id,
        actor=actor,
        device=device,
        branch=device.policy_branch_id,
    )
    return device


# ---------------------------------------------------------------- memberships


@transaction.atomic
def create_user(*, password, email=None, phone=None, display_name=""):
    email, phone = normalize_email(email), normalize_phone(phone)
    if email and User.objects.filter(email=email).exists():
        raise ConflictError("An account with this email already exists.", code="account_exists")
    if phone and User.objects.filter(phone=phone).exists():
        raise ConflictError("An account with this phone already exists.", code="account_exists")
    return User.objects.create_user(
        password=password, email=email, phone=phone, display_name=display_name
    )


@transaction.atomic
def create_membership(*, user, organisation, actor=None):
    subscriptions.check_limit(
        "limits.staff", Membership.objects.filter(status=Membership.Status.ACTIVE).count()
    )
    if Membership.objects.filter(user=user).exists():
        raise ConflictError("This person is already a member.", code="already_member")
    membership = Membership.objects.create(user=user, organisation=organisation, invited_by=actor)
    audit.record(
        action="membership.created",
        target_type="membership",
        target_id=membership.id,
        actor=actor or membership,
        after={"user_id": str(user.id), "status": membership.status},
    )
    return membership


@transaction.atomic
def set_membership_status(membership, status_value, *, actor):
    before = {"status": membership.status}
    membership.status = status_value
    membership.save(update_fields=["status", "updated_at"])
    if status_value != Membership.Status.ACTIVE:
        DeviceToken.objects.filter(membership=membership, revoked_at__isnull=True).update(
            revoked_at=timezone.now()
        )
    audit.record(
        action="membership.updated",
        target_type="membership",
        target_id=membership.id,
        actor=actor,
        before=before,
        after={"status": status_value},
    )
    return membership
