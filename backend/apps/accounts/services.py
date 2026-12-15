"""Authentication, device registration and staff membership commands (ADR-035)."""

import hashlib
import secrets
from datetime import timedelta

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

from . import two_step
from .models import Device, DeviceToken, Membership, User, normalize_email, normalize_phone


class AuthError(DomainError):
    status_code = status.HTTP_401_UNAUTHORIZED
    code = "invalid_credentials"
    title = "Authentication failed"


# Step 5.6 (D-P9): 10 wrong passwords in a row pause the account for 15 minutes.
PAUSE_AFTER = 10
PAUSE_FOR = timedelta(minutes=15)


# ---------------------------------------------------------------- tokens


def hash_token(raw):
    return hashlib.sha256(raw.encode()).hexdigest()


# No look-alike characters (no 0/o, 1/l/i), so it can be read out over the phone (as step 8.5).
_FIRST_PASSWORD_ALPHABET = "abcdefghjkmnpqrstuvwxyz23456789"  # noqa: S105  characters, not a password


def first_password():
    """A password to hand to someone once: four groups of five letters and digits."""
    return "-".join(
        "".join(secrets.choice(_FIRST_PASSWORD_ALPHABET) for _ in range(5)) for _ in range(4)
    )


def _new_raw_token(kind):
    return f"acp_{kind[0]}_{secrets.token_urlsafe(32)}"


def issue_tokens(*, device, membership, family_id=None, setup_only=False):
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
            setup_only=setup_only,
        )
        result[f"{kind}_token"] = raw
        result[f"{kind}_expires_at"] = now + ttl
    result.update(
        device_id=device.id,
        membership_id=membership.id,
        tenant_id=membership.tenant_id,
        two_step_setup_required=setup_only,
        password_change_required=membership.user.must_change_password,
    )
    return result


def revoke_family(family_id):
    DeviceToken.objects.filter(family_id=family_id, revoked_at__isnull=True).update(
        revoked_at=timezone.now()
    )


def _tenant_usable(tenant_id):
    tenant = org_services.get_tenant(tenant_id)
    return tenant.status in (Tenant.Status.ACTIVE, Tenant.Status.WRITE_FROZEN)


def resolve_access_token(raw):
    """Return the active access DeviceToken for a raw bearer token, or None.

    Platform scope: the token is what tells us the business (row-level security, step 8.2).
    """
    with platform_scope():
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

    Platform scope: the token is what tells us the business (row-level security, step 8.2).
    """
    with platform_scope(), transaction.atomic():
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
                device=token.device,
                membership=token.membership,
                family_id=token.family_id,
                setup_only=token.setup_only,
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


def authenticate_credentials(identifier, password, *, device=None):
    """The password step. A wrong password is counted and recorded even though an error is
    returned, so the count commits in its own transaction before the error is raised: the
    calling view must not wrap this in a request transaction (LoginView opts out)."""
    global _DUMMY_HASH
    user = find_user(identifier)
    if user is None:
        # Spend comparable time so response timing does not reveal which accounts exist.
        _DUMMY_HASH = _DUMMY_HASH or make_password("dummy-password-for-timing")
        User(password=_DUMMY_HASH).check_password(password)
        raise AuthError("Incorrect sign-in details.")
    now = timezone.now()
    if user.paused_until and user.paused_until > now:
        # Paused: the password is not even checked, so guessing gets nowhere.
        raise _paused_error(user.paused_until)
    if not user.check_password(password) or not user.is_active:
        with transaction.atomic():
            paused_until = _count_failure(user, device)
        if paused_until:
            raise _paused_error(paused_until)
        raise AuthError("Incorrect sign-in details.")
    if user.failed_sign_ins or user.paused_until:
        User.objects.filter(pk=user.pk).update(failed_sign_ins=0, paused_until=None)
        user.failed_sign_ins, user.paused_until = 0, None
    return user


def confirm_password(user, password):
    """Ask again for the password before something sensitive (the payment provider's keys).
    Counted like a wrong sign-in: ten wrong passwords in a row pause the account. The calling
    view must not run inside the request transaction, so the count commits (see LoginView)."""
    now = timezone.now()
    if user.paused_until and user.paused_until > now:
        raise _paused_error(user.paused_until)
    if not user.check_password(password or ""):
        with transaction.atomic():
            paused_until = _count_failure(user, None)
        if paused_until:
            raise _paused_error(paused_until)
        raise DomainError("The password is not right.", code="wrong_password")
    if user.failed_sign_ins or user.paused_until:
        User.objects.filter(pk=user.pk).update(failed_sign_ins=0, paused_until=None)


def _paused_error(until):
    minutes = max(1, -(-int((until - timezone.now()).total_seconds()) // 60))
    return AuthError(
        f"Too many wrong passwords: this account is paused for {minutes} more minute"
        f"{'' if minutes == 1 else 's'}. An owner or manager can let you in sooner.",
        code="account_paused",
        status_code=status.HTTP_403_FORBIDDEN,
        extra={"paused_until": until.isoformat()},
    )


def _count_failure(user, device):
    """One more wrong password in a row; the tenth pauses the account. Recorded in every
    business the account belongs to (D-P10), with the device when that business knows it.
    Returns the end of the pause when this failure paused the account, else None."""
    user = User.objects.select_for_update().get(pk=user.pk)
    user.failed_sign_ins += 1
    paused = user.failed_sign_ins >= PAUSE_AFTER
    in_a_row = user.failed_sign_ins
    if paused:
        user.paused_until = timezone.now() + PAUSE_FOR
        user.failed_sign_ins = 0
    user.save(update_fields=["failed_sign_ins", "paused_until"])
    installation = (device or {}).get("installation_id")
    for membership in _memberships(user):
        with tenant_context(membership.tenant_id):
            known = (
                Device.objects.filter(installation_id=installation).first()
                if installation
                else None
            )
            audit.record(
                action="auth.sign_in_failed",
                target_type="membership",
                target_id=membership.id,
                device=known,
                after={"in_a_row": in_a_row},
            )
            if paused:
                audit.record(
                    action="auth.paused",
                    target_type="membership",
                    target_id=membership.id,
                    device=known,
                    after={
                        "wrong_passwords": PAUSE_AFTER,
                        "minutes": int(PAUSE_FOR.total_seconds() // 60),
                        "paused_until": user.paused_until.isoformat(),
                    },
                )
    return user.paused_until if paused else None


def _memberships(user):
    with platform_scope():
        return list(Membership.objects.filter(user=user).exclude(status=Membership.Status.REMOVED))


@transaction.atomic
def lift_pause(membership, *, actor):
    """Let someone sign in again before their 15 minutes are up (D-P9). The caller checks who
    may."""
    user = User.objects.select_for_update().get(pk=membership.user_id)
    was = user.paused_until
    user.failed_sign_ins, user.paused_until = 0, None
    user.save(update_fields=["failed_sign_ins", "paused_until"])
    audit.record(
        action="auth.pause_lifted",
        target_type="membership",
        target_id=membership.id,
        actor=actor,
        before={"paused_until": was.isoformat() if was else None},
        after={"paused_until": None},
    )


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


def _check_device_limit():
    subscriptions.check_limit(
        "limits.devices", Device.objects.filter(status=Device.Status.ACTIVE).count()
    )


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
        if device.status == Device.Status.RETIRED:
            _check_device_limit()
            changes["status"], changes["revoked_at"] = Device.Status.ACTIVE, None
        for field, value in changes.items():
            setattr(device, field, value)
        device.save()
        return device

    # Step 9.3: a till first seen during a move would not be known at the new server, and
    # what it sent would be lost. One already registered signs in as usual, so it can still
    # hand over what it holds. After the move (step 9.4) a new one is sent to the new address.
    moved = org_services.moved_to(membership.tenant_id)
    if moved:
        raise org_services.BusinessMoved(moved)
    org_services.require_writable(membership.tenant_id)
    _check_device_limit()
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


def login(*, identifier, password, device, organisation_id=None):
    """The password step. Not in a request transaction: a wrong password is counted even
    though an error is returned (authenticate_credentials). With two-step sign-in on (step
    5.5, paused), nothing is signed in yet: the answer is a short-lived challenge for the
    code; someone who must use two-step and has not set it up gets a session that can only
    set it up."""
    user = authenticate_credentials(identifier, password, device=device)
    with transaction.atomic():
        membership = choose_membership(user, organisation_id)
        if two_step.is_enabled(user):
            return two_step.new_challenge(user=user, membership=membership, device=device)
        with tenant_context(membership.tenant_id):
            return _signed_in(
                user, membership, device, setup_only=two_step.required_for(membership)
            )


def _signed_in(user, membership, device, *, setup_only=False):
    dev = register_device(membership=membership, **device)
    user.last_login = timezone.now()
    user.save(update_fields=["last_login"])
    # Step 5.6 (D-P10): each sign-in, with its device; no IP address is kept.
    audit.record(
        action="auth.signed_in",
        target_type="membership",
        target_id=membership.id,
        actor=membership,
        device=dev,
        branch=dev.policy_branch_id,
    )
    return issue_tokens(device=dev, membership=membership, setup_only=setup_only)


def login_two_step(*, challenge, code):
    """The code step. Not in a request transaction: a wrong code is counted even though an
    error is returned (see two_step.take_challenge)."""
    taken, how = two_step.take_challenge(challenge, code)
    with transaction.atomic(), tenant_context(taken.tenant_id):
        membership = (
            Membership.objects.select_related("user")
            .filter(pk=taken.membership_id, status=Membership.Status.ACTIVE)
            .first()
        )
        if membership is None or not _tenant_usable(taken.tenant_id):
            raise AuthError("Incorrect sign-in details.")
        device = {k: v for k, v in taken.device.items() if v not in (None, "")}
        tokens = _signed_in(membership.user, membership, device)
        if how == "recovery":
            audit.record(
                action="two_step.recovery_code_used",
                target_type="user",
                target_id=membership.user_id,
                actor=membership,
                device=tokens["device_id"],
            )
        return tokens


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


def retire_browser_devices():
    """After a move (step 9.4): a browser keeps its identity by address, so at the new one it
    registers afresh. Its old entry can never be used again, and must not take up one of the
    plan's devices. The desktop app keeps its identity. Returns how many."""
    now = timezone.now()
    return Device.objects.filter(
        status=Device.Status.ACTIVE,
        platform__in=[Device.Platform.WEB, Device.Platform.PWA],
    ).update(status=Device.Status.RETIRED, updated_at=now)


# ---------------------------------------------------------------- memberships


@transaction.atomic
def set_password(user, password, *, actor, keep_family=None):
    """Give an account a new password and sign it out everywhere (every business, every
    device), except the session `keep_family` that is changing its own password. The
    password is never recorded; the audit says only that it changed."""
    user.set_password(password)
    user.must_change_password = False
    user.save(update_fields=["password", "must_change_password", "updated_at"])
    tokens = DeviceToken.objects.filter(membership__user=user, revoked_at__isnull=True)
    if keep_family is not None:
        tokens = tokens.exclude(family_id=keep_family)
    signed_out = tokens.update(revoked_at=timezone.now())
    audit.record(
        action="user.password_changed",
        target_type="user",
        target_id=user.id,
        actor=actor,
        after={"by_self": actor.user_id == user.id, "sessions_ended": signed_out},
    )


def change_own_password(*, membership, token, current_password, new_password):
    user = membership.user
    if not user.check_password(current_password):
        raise DomainError("The current password is not right.", code="wrong_password")
    if user.must_change_password and new_password == current_password:
        raise DomainError("Choose a new password, not the first one.", code="same_password")
    set_password(user, new_password, actor=membership, keep_family=token.family_id)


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
    active = Membership.Status.ACTIVE
    if status_value == active and membership.status != active:
        # Step 9.5: after a smaller plan, a suspended person must not slip back over it.
        subscriptions.check_limit("limits.staff", Membership.objects.filter(status=active).count())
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
