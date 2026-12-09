"""Two-step sign-in (step 5.5, doc 19 §5.6, D-P6 to D-P11): an authenticator app (TOTP) plus
10 one-time recovery codes.

- The secret is stored encrypted with a key from MFA_KEY or, when that is not set, from the
  server's SECRET_KEY (on a local server, backend/.local_secret_key, doc 17 §5). A lost
  key means everyone sets two-step up again; nothing else is lost.
- Asked at sign-in only. A session that is already signed in (a till) keeps working.
- A business can require it of people holding chosen permissions; someone who must use it and
  has not set it up signs in only to set it up (DeviceToken.setup_only).
"""

import base64
import hashlib
import secrets
from datetime import timedelta

from cryptography.fernet import Fernet, InvalidToken
from django.conf import settings
from django.db import transaction
from django.utils import timezone

from apps.audit import services as audit
from apps.organisations import selectors as org_selectors
from apps.platform_core.context import tenant_context
from apps.platform_core.errors import ConflictError, DomainError
from apps.platform_core.policy import effective_permissions

from . import totp
from .models import DeviceToken, Membership, RecoveryCode, SignInChallenge, TwoStep

# Paused by the product owner on 6 Dec 2026, to be revisited with a more practical approach.
# While False: no endpoints, no permissions, sign-in never asks for a code and nobody is
# required to set it up. The code, tables and tests stay, so turning it back on is this switch
# and FEATURE_TWO_STEP in frontend/src/features/auth/two-step-logic.js.
ENABLED = False

ISSUER = "Alfa Calix POS"
RECOVERY_CODE_COUNT = 10
RECOVERY_ALPHABET = "abcdefghjkmnpqrstuvwxyz23456789"  # no 0/o, 1/l/i
CHALLENGE_TTL = timedelta(minutes=5)
CHALLENGE_ATTEMPTS = 5

# Suggested when a business turns the requirement on: people who can manage staff, edit
# roles, change approval rules, export data or edit business settings (doc 19 §5.6).
DEFAULT_REQUIRED_FOR = [
    "access_control.member.edit",
    "access_control.role.edit",
    "approvals.policy.manage",
    "migration.data.export",
    "organisations.organisation.edit",
]


class WrongCode(DomainError):
    code = "wrong_code"
    title = "That code is not right"


# ---------------------------------------------------------------- secrets and codes


def _fernet():
    key = getattr(settings, "MFA_KEY", "") or settings.SECRET_KEY
    return Fernet(base64.urlsafe_b64encode(hashlib.sha256(key.encode()).digest()))


def _encrypt(secret):
    return _fernet().encrypt(secret.encode()).decode()


def _decrypt(stored):
    try:
        return _fernet().decrypt(stored.encode()).decode()
    except InvalidToken:
        return None  # the key changed: this two-step must be set up again


def _normalise_recovery(code):
    return "".join(ch for ch in (code or "").lower() if ch.isalnum())


def _hash_recovery(code):
    return hashlib.sha256(_normalise_recovery(code).encode()).hexdigest()


def _new_recovery_code():
    raw = "".join(secrets.choice(RECOVERY_ALPHABET) for _ in range(10))
    return f"{raw[:5]}-{raw[5:]}"


def _replace_recovery_codes(user):
    RecoveryCode.objects.filter(user=user).delete()
    codes = [_new_recovery_code() for _ in range(RECOVERY_CODE_COUNT)]
    RecoveryCode.objects.bulk_create(
        [RecoveryCode(user=user, code_hash=_hash_recovery(c)) for c in codes]
    )
    return codes


def _looks_like_app_code(code):
    code = (code or "").strip().replace(" ", "")
    return len(code) == totp.DIGITS and code.isdigit()


# ---------------------------------------------------------------- state


def is_enabled(user):
    if not ENABLED:
        return False
    return TwoStep.objects.filter(user=user, confirmed_at__isnull=False).exists()


def enabled_user_ids(user_ids):
    if not ENABLED:
        return set()
    return {
        str(u)
        for u in TwoStep.objects.filter(
            user_id__in=user_ids, confirmed_at__isnull=False
        ).values_list("user_id", flat=True)
    }


def required_for(membership):
    """Must this member use two-step sign-in in this business? Needs the tenant context."""
    if not ENABLED:
        return False
    codes = org_selectors.two_step_for()
    return bool(codes) and bool(set(codes) & effective_permissions(membership))


def status_for(membership, token=None):
    user = membership.user
    enabled = is_enabled(user)
    return {
        "enabled": enabled,
        "required": required_for(membership),
        "setup_required": bool(token is not None and token.setup_only),
        "recovery_codes_left": (
            RecoveryCode.objects.filter(user=user, used_at__isnull=True).count() if enabled else 0
        ),
    }


def check_code(user, code, *, two_step=None):
    """Use an authenticator code or a recovery code. Returns "app" or "recovery"; raises
    WrongCode. Locks the two-step row, so call inside a transaction."""
    two_step = two_step or (
        TwoStep.objects.select_for_update().filter(user=user, confirmed_at__isnull=False).first()
    )
    if two_step is None:
        raise WrongCode("Two-step sign-in is not on for this account.")
    if _looks_like_app_code(code):
        secret = _decrypt(two_step.secret)
        step = totp.match(secret, code, after_step=two_step.last_step) if secret else None
        if step is None:
            raise WrongCode("That code is not right, or was already used. Wait for a new one.")
        two_step.last_step = step
        two_step.save(update_fields=["last_step"])
        return "app"
    recovery = (
        RecoveryCode.objects.select_for_update()
        .filter(user=user, code_hash=_hash_recovery(code), used_at__isnull=True)
        .first()
    )
    if recovery is None or not _normalise_recovery(code):
        raise WrongCode("That code is not right, or was already used.")
    recovery.used_at = timezone.now()
    recovery.save(update_fields=["used_at"])
    return "recovery"


# ---------------------------------------------------------------- my own two-step


def _require_password(user, password):
    if not user.check_password(password or ""):
        raise DomainError("The password is not right.", code="wrong_password")


@transaction.atomic
def start_setup(membership, *, password):
    """Step 1: a new secret for the app. Not on until confirmed with a code from the app."""
    user = membership.user
    _require_password(user, password)
    if is_enabled(user):
        raise ConflictError("Two-step sign-in is already on.", code="two_step_already_on")
    secret = totp.new_secret()
    TwoStep.objects.update_or_create(
        user=user, defaults={"secret": _encrypt(secret), "confirmed_at": None, "last_step": None}
    )
    account = user.email or user.phone or user.display_name
    return {
        "secret": secret,
        "otpauth_uri": totp.provisioning_uri(secret, account=account, issuer=ISSUER),
    }


@transaction.atomic
def confirm_setup(membership, *, code):
    """Step 2: the first code from the app turns two-step on; the recovery codes are shown
    once. Sessions that could only set it up become ordinary sessions."""
    user = membership.user
    two_step = TwoStep.objects.select_for_update().filter(user=user).first()
    if two_step is None:
        raise DomainError("Start the set-up first.", code="two_step_not_set_up")
    if two_step.enabled:
        raise ConflictError("Two-step sign-in is already on.", code="two_step_already_on")
    secret = _decrypt(two_step.secret)
    step = totp.match(secret, code) if secret else None
    if step is None:
        raise WrongCode("That code is not right. Check the phone's clock and try the new code.")
    two_step.confirmed_at = timezone.now()
    two_step.last_step = step
    two_step.save(update_fields=["confirmed_at", "last_step"])
    codes = _replace_recovery_codes(user)
    DeviceToken.objects.filter(membership__user=user, setup_only=True).update(setup_only=False)
    audit.record(action="two_step.enabled", target_type="user", target_id=user.id, actor=membership)
    return codes


@transaction.atomic
def renew_recovery_codes(membership, *, password, code):
    user = membership.user
    _require_password(user, password)
    check_code(user, code)
    codes = _replace_recovery_codes(user)
    audit.record(
        action="two_step.recovery_codes_renewed",
        target_type="user",
        target_id=user.id,
        actor=membership,
    )
    return codes


@transaction.atomic
def disable_own(membership, *, password, code):
    user = membership.user
    _require_password(user, password)
    if required_for(membership):
        raise DomainError(
            "This business requires two-step sign-in for you, so it cannot be turned off.",
            code="two_step_is_required",
        )
    check_code(user, code)
    _remove(user)
    audit.record(
        action="two_step.disabled", target_type="user", target_id=user.id, actor=membership
    )


def _remove(user):
    TwoStep.objects.filter(user=user).delete()
    RecoveryCode.objects.filter(user=user).delete()
    SignInChallenge.objects.filter(user=user, used_at__isnull=True).update(used_at=timezone.now())


@transaction.atomic
def reset_for(membership, *, actor):
    """Someone lost their phone: turn their two-step off; they set it up again (from Staff,
    by an owner or general manager; the caller checks who may)."""
    user = membership.user
    was_on = is_enabled(user)
    _remove(user)
    audit.record(
        action="two_step.reset",
        target_type="membership",
        target_id=membership.id,
        actor=actor,
        before={"enabled": was_on},
        after={"enabled": False},
    )


def reset_on_server(user):
    """`manage reset_two_step` on the server (D-P11): for the last owner who lost both the
    phone and the recovery codes. Recorded in each business the person belongs to."""
    from apps.platform_core.context import platform_scope

    with transaction.atomic():
        _remove(user)
        with platform_scope():
            memberships = list(Membership.objects.filter(user=user))
        for m in memberships:
            with tenant_context(m.tenant_id):
                audit.record(
                    action="two_step.reset",
                    target_type="membership",
                    target_id=m.id,
                    after={"enabled": False, "on_server": True},
                )
    return len(memberships)


# ---------------------------------------------------------------- the sign-in challenge


def new_challenge(*, user, membership, device):
    raw = f"acp_c_{secrets.token_urlsafe(32)}"
    expires = timezone.now() + CHALLENGE_TTL
    SignInChallenge.objects.create(
        user=user,
        membership_id=membership.id,
        tenant_id=membership.tenant_id,
        device={k: (str(v) if v is not None else None) for k, v in device.items()},
        token_hash=hashlib.sha256(raw.encode()).hexdigest(),
        expires_at=expires,
    )
    return {"two_step_required": True, "challenge": raw, "challenge_expires_at": expires}


def take_challenge(raw, code):
    """Check the code for a sign-in challenge. Returns (challenge, how) on success. A wrong
    code counts against the challenge and must be kept even though an error is returned, so
    this commits before raising: the calling view opts out of the request transaction."""
    from .services import AuthError

    with transaction.atomic():
        challenge = (
            SignInChallenge.objects.select_for_update()
            .select_related("user")
            .filter(token_hash=hashlib.sha256((raw or "").encode()).hexdigest())
            .first()
        )
        if (
            challenge is None
            or challenge.used_at
            or challenge.expires_at <= timezone.now()
            or not challenge.user.is_active
        ):
            raise AuthError(
                "This sign-in has expired. Enter your password again.", code="challenge_expired"
            )
        try:
            with transaction.atomic():
                how = check_code(challenge.user, code)
        except WrongCode as wrong:
            challenge.attempts += 1
            fields = ["attempts"]
            if challenge.attempts >= CHALLENGE_ATTEMPTS:
                challenge.used_at = timezone.now()
                fields.append("used_at")
            challenge.save(update_fields=fields)
            error = AuthError(str(wrong.detail), code="wrong_code")
            if challenge.used_at:
                error = AuthError(
                    "Too many wrong codes. Enter your password again.", code="challenge_expired"
                )
        else:
            challenge.used_at = timezone.now()
            challenge.save(update_fields=["used_at"])
            return challenge, how
    raise error
