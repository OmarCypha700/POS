"""Staff accounts and sign-in: a password plus an authenticator-app code, always (D8-7)."""

from dataclasses import dataclass
from datetime import timedelta

from django.contrib.auth import authenticate, get_user_model
from django.contrib.auth.models import Group, Permission
from django.contrib.auth.password_validation import validate_password
from django.db import transaction
from django.utils import timezone

from cc.core import crypto, totp
from cc.stafflog.services import record

from .models import StaffCode

MAX_FAILURES = 5
LOCK_MINUTES = 15

# What each role may do, as Django permissions ("app.codename").
ROLES = {
    "support": [
        "registry.view_customer",
        "registry.view_installation",
        "registry.view_vps",
        "registry.view_supportnote",
        "registry.add_supportnote",
        "stafflog.view_staffevent",
    ],
    "operations": [
        "registry.view_customer",
        "registry.add_customer",
        "registry.change_customer",
        "registry.view_installation",
        "registry.add_installation",
        "registry.change_installation",
        "registry.view_vps",
        "registry.add_vps",
        "registry.change_vps",
        "registry.view_supportnote",
        "registry.add_supportnote",
        "vault.view_secret",
        "vault.add_secret",
        "vault.change_secret",
        "vault.reveal_secret",
        "provisioning.view_removal",
        "provisioning.provision_installation",
        "provisioning.request_removal",
        "provisioning.confirm_removal",
        "stafflog.view_staffevent",
    ],
}
ADMIN_ROLE = "admin"


class StaffError(ValueError):
    pass


def role_group(role):
    """The group for `role`, with exactly its permissions."""
    group, _ = Group.objects.get_or_create(name=role.capitalize())
    perms = []
    for name in ROLES[role]:
        app_label, codename = name.split(".")
        perms.append(Permission.objects.get(content_type__app_label=app_label, codename=codename))
    group.permissions.set(perms)
    return group


def _seal_for(user, secret):
    return crypto.seal(secret, StaffCode.purpose(user.pk))


def secret_of(code):
    return crypto.open_sealed(code.key_id, code.sealed, StaffCode.purpose(code.user_id))


@transaction.atomic
def create_staff(username, email, password, role, *, by):
    """A new staff account that can't sign in until its code is confirmed. Returns
    (user, secret); the secret is shown once to whoever sets up the phone."""
    User = get_user_model()
    if role not in ROLES and role != ADMIN_ROLE:
        raise StaffError(f"Role must be one of: {', '.join([*ROLES, ADMIN_ROLE])}.")
    if User.objects.filter(username__iexact=username).exists():
        raise StaffError(f"{username} already exists.")
    user = User(username=username, email=email, is_staff=True, is_superuser=role == ADMIN_ROLE)
    validate_password(password, user)
    user.set_password(password)
    user.save()
    if role != ADMIN_ROLE:
        user.groups.add(role_group(role))
    secret = totp.new_secret()
    key_id, sealed = _seal_for(user, secret)
    StaffCode.objects.create(user=user, key_id=key_id, sealed=sealed)
    record(by, "staff.added", obj=user, fields=["role"], reason=f"role: {role}")
    return user, secret


@transaction.atomic
def new_code(user, *, by):
    """Replace a staff member's secret (lost phone). The account can't sign in until the new
    code is confirmed. Returns the secret."""
    secret = totp.new_secret()
    key_id, sealed = _seal_for(user, secret)
    StaffCode.objects.update_or_create(
        user=user,
        defaults={
            "key_id": key_id,
            "sealed": sealed,
            "confirmed": False,
            "last_step": -1,
            "failed_attempts": 0,
            "locked_until": None,
        },
    )
    record(by, "staff.code_replaced", obj=user)
    return secret


@transaction.atomic
def confirm_code(user, code, *, by):
    """Prove the phone was set up: the first code makes the secret usable."""
    staff_code = StaffCode.objects.select_for_update().get(user=user)
    step = totp.matching_step(secret_of(staff_code), code, after_step=staff_code.last_step)
    if step is None:
        return False
    staff_code.confirmed, staff_code.last_step = True, step
    staff_code.save(update_fields=["confirmed", "last_step"])
    record(by, "staff.code_confirmed", obj=user)
    return True


def use_fresh_code(user, code):
    """True if `code` is the staff member's current code and has not been used before (not
    even to sign in). Used to confirm a sensitive step: showing a secret, provisioning,
    removing an installation. The code is then spent."""
    with transaction.atomic():
        staff_code = StaffCode.objects.select_for_update().filter(user=user).first()
        if staff_code is None or not staff_code.confirmed:
            return False
        step = totp.matching_step(secret_of(staff_code), code, after_step=staff_code.last_step)
        if step is None:
            return False
        staff_code.last_step = step
        staff_code.save(update_fields=["last_step"])
    return True


@dataclass
class SignIn:
    user: object = None
    locked: bool = False


def sign_in(username, password, code, *, request=None):
    """Check all three together. The answer never says which one was wrong. Five failures
    lock the account for 15 minutes; a code is accepted once only."""
    User = get_user_model()
    user = User.objects.filter(username__iexact=username).first()
    now = timezone.now()
    with transaction.atomic():
        staff_code = (
            StaffCode.objects.select_for_update().filter(user=user).first() if user else None
        )
        if staff_code and staff_code.locked_until and staff_code.locked_until > now:
            record(username or "(blank)", "staff.sign_in_refused", reason="locked", request=request)
            return SignIn(locked=True)
        good = (
            user is not None
            and staff_code is not None
            and staff_code.confirmed
            and authenticate(request, username=user.get_username(), password=password) is not None
        )
        step = None
        if good:
            step = totp.matching_step(secret_of(staff_code), code, after_step=staff_code.last_step)
        if step is None:
            if staff_code is not None:
                staff_code.failed_attempts += 1
                if staff_code.failed_attempts >= MAX_FAILURES:
                    staff_code.locked_until = now + timedelta(minutes=LOCK_MINUTES)
                    staff_code.failed_attempts = 0
                staff_code.save(update_fields=["failed_attempts", "locked_until"])
            record(username or "(blank)", "staff.sign_in_failed", request=request)
            return SignIn()
        staff_code.last_step, staff_code.failed_attempts = step, 0
        staff_code.locked_until = None
        staff_code.save(update_fields=["last_step", "failed_attempts", "locked_until"])
    record(user, "staff.signed_in", request=request)
    return SignIn(user=user)
