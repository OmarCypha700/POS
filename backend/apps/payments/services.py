"""Payments through the business's own provider account (step 6.1, doc 21 §5.2, ADR-052).

The one rule: an attempt becomes `succeeded` only in `_apply_check`, from the provider's answer
to the server's own check (`verify`), for the amount and currency asked. A signed webhook makes
that check happen at once; it never decides alone. A forged or repeated webhook changes
nothing. Credentials never appear in logs, errors, audit entries or API responses.
"""

import hashlib
import logging
import uuid
from datetime import timedelta
from decimal import Decimal

from django.conf import settings
from django.db import IntegrityError, transaction
from django.utils import timezone

from apps.accounts import services as accounts
from apps.accounts import two_step
from apps.audit import services as audit
from apps.organisations import selectors as org_selectors
from apps.organisations import services as org_services
from apps.organisations.models import Tenant
from apps.platform_core.context import current_tenant_id, platform_scope, tenant_context
from apps.platform_core.errors import (
    ConflictError,
    DomainError,
    EntitlementExceeded,
    NotFoundError,
    PermissionDeniedError,
)
from apps.platform_core.money import format_money, validate_money
from apps.platform_core.policy import check
from apps.subscriptions import services as subscriptions

from . import crypto, providers
from .models import PaymentAttempt, ProviderAccount, ProviderEvent, ProviderRefund

logger = logging.getLogger(__name__)

ENTITLEMENT = "features.payments_gateway"  # D6-4: Business plan and up
USE = "payments.gateway.use"
TILL_TIMEOUT = timedelta(minutes=3)  # D6-7
CHECK_WINDOW = timedelta(hours=24)  # D6-7: checked this long, then expired
MIN_CHECK_INTERVAL = timedelta(seconds=3)  # §5.3 step 2: at most this often per attempt
MAX_WEBHOOK_BYTES = 64 * 1024

Status = PaymentAttempt.Status
Outcome = ProviderEvent.Outcome
# Still asked about: the customer may yet pay, even after the cashier cancelled.
CHECKED = (Status.REQUESTED, Status.PENDING, Status.CANCELLED)


class NoPaymentAccount(DomainError):
    code = "no_payment_account"
    title = "This business has no payment-provider account connected"


# ---------------------------------------------------------------- accounts


def _provider(code):
    provider = providers.get(code)
    if provider is None:
        raise DomainError(
            "This server does not offer that payment provider.",
            code="unknown_provider",
            extra={"field": "provider"},
        )
    return provider


def _account_snapshot(account):
    # Never the credentials: only the hint (exit criterion 8).
    return audit.snapshot(
        account, ["provider", "mode", "display_name", "credentials_hint", "status", "key_source"]
    )


def _confirm(actor, password):
    """The owner's password again, before any key goes in. Counted like a wrong sign-in."""
    accounts.confirm_password(actor.user, password)


def _live_needs_two_step(actor, mode):
    """A live (real-money) key is only taken from an owner who has two-step sign-in on, so a
    stolen password alone cannot point a business's payments somewhere else."""
    if (
        mode == ProviderAccount.Mode.LIVE
        and two_step.ENABLED
        and not two_step.is_enabled(actor.user)
    ):
        raise DomainError(
            "Turn on two-step sign-in for your account before connecting a live payment account.",
            code="two_step_needed_for_live",
        )


def server_key_allowed():
    """A server's own key is for one business only: never on a shared server."""
    return settings.DEPLOYMENT_MODE != "shared"


def create_account(*, actor, password, **fields):
    """Connect the business's account. The password is checked first and outside the
    transaction, so a wrong one is counted even though the request then fails."""
    _confirm(actor, password)
    return _create_account(actor=actor, **fields)


@transaction.atomic
def _create_account(
    *, actor, provider, mode=None, credentials=None, display_name="", use_server_key=False
):
    adapter = _provider(provider)
    if use_server_key:
        if not server_key_allowed():
            raise DomainError(
                "This server is shared by several businesses, so it has no key of its own to "
                "use. Enter your own account's keys.",
                code="server_key_not_allowed",
            )
        found = adapter.server_credentials()
        if found is None:
            raise DomainError(
                f"This server has no {adapter.name} key set. Whoever runs the server adds it "
                "to the server's settings.",
                code="provider_not_configured",
            )
        clean, mode = found
        hint, source = "set on the server", ProviderAccount.KeySource.SERVER
    else:
        if mode not in ProviderAccount.Mode.values:
            raise DomainError(
                "Choose test or live.", code="validation_error", extra={"field": "mode"}
            )
        source = ProviderAccount.KeySource.ENTERED
        clean = hint = None
    if mode not in adapter.modes:
        raise DomainError(
            f"{adapter.name} has no {mode} mode.", code="unknown_mode", extra={"field": "mode"}
        )
    if mode == ProviderAccount.Mode.LIVE and not settings.PAYMENTS_LIVE_ALLOWED:
        raise DomainError(
            "Live payments are not switched on yet. Connect the provider's test mode first.",
            code="live_payments_off",
            extra={"field": "mode"},
        )
    _live_needs_two_step(actor, mode)
    if ProviderAccount.objects.filter(provider=provider, mode=mode).exists():
        raise ConflictError(
            "This business already has that account. Replace its keys instead.",
            code="provider_account_exists",
        )
    if source == ProviderAccount.KeySource.ENTERED:
        clean, hint = adapter.clean_credentials(credentials, mode)
    account = ProviderAccount.objects.create(
        provider=provider,
        mode=mode,
        display_name=(display_name or "").strip() or adapter.name,
        credentials=crypto.encrypt(clean) if source == ProviderAccount.KeySource.ENTERED else "",
        credentials_hint=hint,
        key_source=source,
        created_by=actor,
    )
    audit.record(
        action="payments.account_connected",
        target_type="payments.provideraccount",
        target_id=account.pk,
        actor=actor,
        after=_account_snapshot(account),
    )
    _tell_owners(account, "connected")
    return account


def update_account(account, *, actor, credentials=None, password=None, **fields):
    """Change the account. New keys need the password, checked first and outside the
    transaction, so a wrong one is counted even though the request then fails."""
    if credentials is not None:
        _confirm(actor, password)
    return _update_account(account, actor=actor, credentials=credentials, **fields)


@transaction.atomic
def _update_account(account, *, actor, display_name=None, status=None, credentials=None):
    replaced = credentials is not None
    if replaced:
        if account.key_source == ProviderAccount.KeySource.SERVER:
            raise DomainError(
                "This account uses the server's own key. Change it in the server's settings.",
                code="server_key_in_use",
            )
        _live_needs_two_step(actor, account.mode)
    before = _account_snapshot(account)
    if display_name is not None:
        account.display_name = display_name.strip() or account.display_name
    if status is not None:
        if status not in ProviderAccount.Status.values:
            raise DomainError("Choose active or disabled.", code="validation_error")
        account.status = status
    if replaced:
        clean, hint = _provider(account.provider).clean_credentials(credentials, account.mode)
        account.credentials = crypto.encrypt(clean)
        account.credentials_hint = hint
        account.last_checked_at = None
        account.last_check_ok = None
        account.last_check_message = ""
    account.save()
    after = _account_snapshot(account)
    if after != before or replaced:
        audit.record(
            action="payments.account_changed",
            target_type="payments.provideraccount",
            target_id=account.pk,
            actor=actor,
            before=before,
            after={**after, "keys_replaced": replaced},
        )
        _tell_owners(account, "keys_replaced" if replaced else "changed")
    return account


ACCOUNT_WORDS = {
    "connected": "A payment account was connected",
    "keys_replaced": "The payment account's keys were replaced",
    "changed": "The payment account was changed",
}


def _tell_owners(account, what):
    """Email and SMS the people who manage the payment account (ADR-063's alert, ADR-065).
    A message that cannot be queued never stops the change."""
    from apps.messaging import services as messaging
    from apps.organisations.models import Organisation

    organisation = Organisation.objects.first()
    business = (
        (organisation.trading_name or organisation.legal_name) if organisation else "your business"
    )
    line = f"{ACCOUNT_WORDS[what]} at {business} ({account.mode} mode)."
    messaging.notify_people_who_can(
        "payments.account.manage",
        kind="payment_account",
        event_id=f"{account.pk}:{timezone.now().isoformat()}",
        subject="Payment account changed",
        text=f"{line} If this was not you, sign in to Alfa Calix POS and check Payments.",
    )


def _frozen(tenant_id):
    """Is the business frozen for a move? A freeze waits for whoever has asked this."""
    return org_services.status_for_write(tenant_id) == Tenant.Status.WRITE_FROZEN


def _credentials(account):
    """The provider's keys for this account: the owner's own, decrypted, or (on a dedicated or
    local server) the server's. Never a server key on a shared server, and never a live key
    for an account recorded as test, or the reverse."""
    if account.key_source == ProviderAccount.KeySource.SERVER:
        adapter = providers.get(account.provider)
        found = adapter.server_credentials() if adapter and server_key_allowed() else None
        if found is None:
            raise DomainError(
                "This server has no key set for this provider. Whoever runs the server must "
                "add it to the server's settings.",
                code="provider_not_configured",
            )
        creds, mode = found
        if mode != account.mode:
            raise DomainError(
                f"This account was connected in {account.mode} mode, but the server's key is "
                f"now a {mode} key. Connect the account again.",
                code="provider_mode_changed",
            )
        return creds
    creds = crypto.decrypt(account.credentials)
    if creds is None:
        raise DomainError(
            "The keys for this account can no longer be read (the server's key changed). "
            "The owner must enter them again.",
            code="provider_keys_unreadable",
        )
    return creds


@transaction.atomic
def check_account(account, *, actor):
    """Whether the provider accepts the keys. Changes nothing but the check fields."""
    adapter = _provider(account.provider)
    try:
        ok, message = adapter.check_account(_credentials(account), account.mode)
    except providers.ProviderUnavailable as exc:
        ok, message = False, f"Could not reach {adapter.name}: {exc}"[:200]
    account.last_checked_at = timezone.now()
    account.last_check_ok = ok
    account.last_check_message = message[:200]
    account.save(update_fields=["last_checked_at", "last_check_ok", "last_check_message"])
    audit.record(
        action="payments.account_checked",
        target_type="payments.provideraccount",
        target_id=account.pk,
        actor=actor,
        after={"ok": ok, "message": account.last_check_message},
    )
    return account


def active_account():
    return (
        ProviderAccount.objects.filter(status=ProviderAccount.Status.ACTIVE)
        .order_by(
            "-mode",
            "created_at",  # "test" sorts after "live": a live account is used first
        )
        .first()
    )


# ---------------------------------------------------------------- asking for a payment


LINK = "link"  # a checkout page shown as a QR code at the till (step 6.3)


def mask_phone(phone):
    return phone[:3] + "*" * max(len(phone) - 6, 0) + phone[-3:]


def _clean_phone(phone):
    """A Ghana mobile number as 0XXXXXXXXX."""
    digits = "".join(ch for ch in str(phone or "") if ch.isdigit())
    if digits.startswith("233") and len(digits) == 12:
        digits = "0" + digits[3:]
    if not (len(digits) == 10 and digits.startswith("0")):
        raise DomainError(
            "Enter the customer's mobile money number, for example 024 123 4567.",
            code="invalid_phone",
            extra={"field": "phone"},
        )
    return digits


def _snapshot(attempt):
    return {
        "status": attempt.status,
        "amount": format_money(attempt.amount, attempt.currency),
        "currency": attempt.currency,
        "channel": attempt.channel,
        "paid_method": attempt.paid_method,
        "network": attempt.network,
        "customer_phone": attempt.customer_phone_masked,
        "reference": attempt.reference,
        "provider_reference": attempt.provider_reference,
        "sale_id": str(attempt.sale_id) if attempt.sale_id else None,
    }


def _record(action, attempt, *, actor=None, before=None, reason=""):
    audit.record(
        action=action,
        target_type="payments.paymentattempt",
        target_id=attempt.pk,
        actor=actor,
        device=attempt.device_id,
        branch=attempt.branch_id,
        before=before,
        after=_snapshot(attempt),
        reason=reason,
    )


@transaction.atomic
def request_payment(
    *,
    actor,
    device,
    attempt_id,
    register_id,
    amount,
    channel,
    network,
    phone,
    sale_id=None,
    customer_email="",
):
    """Ask the customer to pay through the business's provider account (§5.3 step 2).

    Asking again with the same attempt id returns the first attempt and asks nobody twice.
    """
    existing = PaymentAttempt.objects.filter(pk=attempt_id).first()
    if existing is not None:
        if existing.membership_id != actor.pk or str(existing.register_id) != str(register_id):
            raise ConflictError("That payment id is already used.", code="conflict")
        return existing, False

    if not subscriptions.feature(ENTITLEMENT):
        raise EntitlementExceeded(
            "Your plan does not include payments through a provider.",
            extra={"entitlement": ENTITLEMENT, "limit": None},
        )
    register = org_selectors.get_register(register_id)
    if register is None:
        raise DomainError(
            "The till named is not part of this business.",
            code="invalid_register",
            extra={"field": "register"},
        )
    if not check(actor, USE, branch_id=register.branch_id, register_id=register.pk):
        raise PermissionDeniedError("You may not ask for payments at this till.")
    account = active_account()
    if account is None:
        raise NoPaymentAccount(
            "Connect a payment-provider account first (owner: Settings, Payments)."
        )
    adapter = _provider(account.provider)
    link = channel == LINK
    if link:
        # A checkout page shown as a QR code (step 6.3): the customer chooses how to pay on
        # their own phone, so there is no number or network to ask for.
        if not adapter.link_methods:
            raise DomainError(
                f"{adapter.name} has no checkout page here.",
                code="validation_error",
                extra={"field": "channel"},
            )
        network, phone = "", ""
    elif channel not in adapter.channels:
        raise DomainError(
            "That way of paying is not offered.",
            code="validation_error",
            extra={"field": "channel"},
        )
    elif network not in adapter.channels[channel]:
        raise DomainError(
            "Choose the customer's network.", code="validation_error", extra={"field": "network"}
        )
    currency = org_selectors.business_currency().get("currency", "GHS")
    amount = validate_money(amount, currency)
    if amount <= 0:
        raise DomainError("The amount must be more than zero.", code="invalid_amount")
    if not link:
        phone = _clean_phone(phone)
    customer_email = (customer_email or "").strip()
    if adapter.needs_email and not customer_email:
        # S9 §1: Paystack needs one and we never make one up (asked of Paystack, S9 §7).
        raise DomainError(
            f"{adapter.name} needs the customer's email address for this payment.",
            code="email_required",
            extra={"field": "customer_email"},
        )
    credentials = _credentials(account)

    now = timezone.now()
    attempt = PaymentAttempt.objects.create(
        id=attempt_id,
        account=account,
        provider=account.provider,
        reference=f"acp_{attempt_id.hex}",
        sale_id=sale_id,
        branch_id=register.branch_id,
        register=register,
        device=device,
        membership=actor,
        amount=amount,
        currency=currency,
        channel=channel,
        network=network,
        customer_phone_masked=mask_phone(phone) if phone else "",
        requested_at=now,
        till_timeout_at=now + TILL_TIMEOUT,
        check_until=now + CHECK_WINDOW,
    )
    try:
        if link:
            result = adapter.create_link(attempt, credentials, email=customer_email)
        else:
            result = adapter.initiate(
                attempt, credentials, phone=phone, network=network, email=customer_email
            )
    except providers.ProviderUnavailable as exc:
        # It may or may not have reached the provider: the checks will find out.
        logger.warning("payment request %s: provider unavailable: %s", attempt.reference, exc)
        result = providers.InitiateResult(
            status="unknown", message=f"Could not reach {adapter.name}; checking."
        )
    attempt.provider_reference = result.provider_reference
    attempt.provider_data = result.data
    attempt.message = result.message[:200]
    if result.status == "pending":
        attempt.status = Status.PENDING
    elif result.status == "failed":
        attempt.status = Status.FAILED
    attempt.save()
    _record("payments.requested", attempt, actor=actor)
    if attempt.status == Status.FAILED:
        _record("payments.failed", attempt, reason=attempt.message)
    return attempt, True


@transaction.atomic
def cancel(attempt, *, actor):
    """The cashier stops waiting. The provider is still asked about it until it expires, so a
    customer who pays late shows up (as paid, not used, step 6.5)."""
    attempt = PaymentAttempt.objects.select_for_update().get(pk=attempt.pk)
    if attempt.status not in (Status.REQUESTED, Status.PENDING):
        raise ConflictError(
            "This payment has already finished.",
            code="payment_finished",
            extra={"status": attempt.status},
        )
    before = _snapshot(attempt)
    attempt.status = Status.CANCELLED
    attempt.cancelled_by = actor
    attempt.message = "Cancelled at the till."
    attempt.save()
    _record("payments.cancelled", attempt, actor=actor, before=before)
    return attempt


# ---------------------------------------------------------------- the server check


def _apply_check(attempt, result, *, source):
    """Move the attempt on from the provider's answer to our own check. Idempotent: the same
    answer twice changes nothing the second time. Returns the audit action taken, or None."""
    before = _snapshot(attempt)
    if result.provider_reference and not attempt.provider_reference:
        attempt.provider_reference = result.provider_reference
    action = None
    if result.status == "succeeded":
        if attempt.status in (Status.SUCCEEDED, Status.MISMATCH):
            return None
        attempt.confirmed_amount = result.amount
        attempt.confirmed_currency = result.currency or ""
        attempt.provider_fee = result.fee
        if result.amount != attempt.amount or (result.currency or "") != attempt.currency:
            attempt.status = Status.MISMATCH
            attempt.message = (
                f"The provider confirmed {result.currency} "
                f"{format_money(result.amount, result.currency or attempt.currency)}, "
                f"not {attempt.currency} {format_money(attempt.amount, attempt.currency)}. "
                "Not counted as paid: a manager must check it."
            )
            action = "payments.mismatch"
        else:
            late = attempt.status in (Status.CANCELLED, Status.EXPIRED)
            # A checkout link is paid however the customer chose; otherwise as asked.
            attempt.paid_method = result.method or (
                "" if attempt.channel == LINK else attempt.channel
            )
            attempt.status = Status.SUCCEEDED
            attempt.verified_at = timezone.now()
            attempt.verification_source = source
            attempt.message = (
                "Paid after the till stopped waiting."
                if late
                else "Paid, confirmed by the provider."
            )
            action = "payments.succeeded"
    elif result.status in ("failed", "not_found"):
        if attempt.status in (Status.REQUESTED, Status.PENDING):
            attempt.status = Status.FAILED
            attempt.message = (result.message or "The payment did not go through.")[:200]
            action = "payments.failed"
    elif result.status == "pending":
        if attempt.status == Status.REQUESTED:
            attempt.status = Status.PENDING
        attempt.message = (result.message or attempt.message)[:200]
    attempt.save()
    if action:
        _record(action, attempt, before=before, reason=attempt.message)
    return action


def _expire_if_due(attempt, now):
    if now > attempt.check_until and attempt.status in (Status.REQUESTED, Status.PENDING):
        before = _snapshot(attempt)
        attempt.status = Status.EXPIRED
        attempt.message = "No answer from the provider within 24 hours."
        attempt.save()
        _record("payments.expired", attempt, before=before, reason=attempt.message)
        return True
    return False


@transaction.atomic
def check_now(attempt, *, source=PaymentAttempt.Source.SERVER_CHECK, force=False):
    """Ask the provider about the attempt (the server-to-server check). Called by the till's
    status requests (at most every MIN_CHECK_INTERVAL), a webhook (at once) and the
    scheduled `check_payments` command. Returns the attempt as it now is."""
    if _frozen(attempt.tenant_id):
        return attempt  # step 9.3: the new server asks, not this one
    attempt = PaymentAttempt.objects.select_for_update().get(pk=attempt.pk)
    now = timezone.now()
    if attempt.status not in CHECKED or _expire_if_due(attempt, now):
        return attempt
    if now > attempt.check_until:
        return attempt  # cancelled, and the window has passed
    if not force and attempt.last_checked_at and now - attempt.last_checked_at < MIN_CHECK_INTERVAL:
        return attempt
    attempt.last_checked_at = now
    attempt.check_count += 1
    account = ProviderAccount.objects.get(pk=attempt.account_id)
    adapter = _provider(account.provider)
    try:
        result = adapter.verify(attempt, _credentials(account))
    except providers.ProviderUnavailable as exc:
        logger.warning("payment check %s: provider unavailable: %s", attempt.reference, exc)
        attempt.save(update_fields=["last_checked_at", "check_count"])
        return attempt
    _apply_check(attempt, result, source=source)
    return attempt


def check_due(now=None, limit=500):
    """Every attempt still being asked about (`manage check_payments`, D6-6)."""
    now = now or timezone.now()
    due = PaymentAttempt.objects.filter(status__in=CHECKED).order_by("requested_at")[:limit]
    counts = {}
    for attempt in due:
        try:
            after = check_now(attempt, force=True)
        except DomainError as exc:
            # One account whose keys can't be read (a moved one, until they are entered
            # again) must not stop the checks of everyone else.
            logger.warning("payment check %s: %s", attempt.reference, exc)
            after = attempt
        counts[after.status] = counts.get(after.status, 0) + 1
    return counts


# ---------------------------------------------------------------- webhooks


def receive_webhook(account, *, body, headers):
    """Store the event raw first, then act on it (§5.2). Returns the ProviderEvent.

    - A bad signature: stored, nothing else.
    - An event already stored: stored as a duplicate of it, nothing else.
    - Otherwise: the server check runs at once; only its answer moves the payment.
    """
    adapter = _provider(account.provider)
    now = timezone.now()
    text = body.decode("utf-8", errors="replace")
    try:
        creds = _credentials(account)
    except DomainError:
        signature = providers.SignatureResult(False, "The account's keys cannot be read.")
    else:
        signature = adapter.verify_signature(body, headers, creds)
    parsed = None
    if signature.valid:
        try:
            parsed = adapter.parse_webhook(body)
        except (ValueError, KeyError, TypeError):
            parsed = None
    event_id = parsed.event_id if parsed else "sha256:" + hashlib.sha256(body).hexdigest()
    fields = {
        "account": account,
        "provider": account.provider,
        "event_id": event_id[:150],
        "event_type": (parsed.event_type if parsed else "")[:80],
        "reference": (parsed.reference if parsed else "")[:100],
        "raw_body": text,
        "signature_header": adapter.signature_value(headers)[:500],
        "signature_valid": signature.valid,
        "signature_detail": signature.detail[:200],
        "received_at": now,
    }
    if not signature.valid:
        logger.warning("payment webhook for account %s: bad signature", account.pk)
        return ProviderEvent.objects.create(**fields, outcome=Outcome.BAD_SIGNATURE)
    if parsed is None:
        return ProviderEvent.objects.create(
            **fields, outcome=Outcome.IGNORED, outcome_detail="Not an event we can read."
        )
    try:
        with transaction.atomic():
            event = ProviderEvent.objects.create(**fields, outcome=Outcome.RECEIVED)
    except IntegrityError:
        first = ProviderEvent.objects.filter(
            account=account,
            event_id=fields["event_id"],
            signature_valid=True,
            duplicate_of__isnull=True,
        ).first()
        return ProviderEvent.objects.create(
            **fields,
            outcome=Outcome.DUPLICATE,
            duplicate_of=first,
            outcome_detail="Already received; nothing changed.",
        )
    _process(event, parsed)
    return event


def _process(event, parsed):
    if parsed.kind == "refund":
        _process_refund_event(event, parsed)
        return
    if parsed.says == "other":
        event.outcome = Outcome.IGNORED
        event.outcome_detail = "An event type that does not change a payment."
    else:
        attempt = PaymentAttempt.objects.filter(
            account_id=event.account_id, reference=parsed.reference
        ).first()
        if attempt is None:
            event.outcome = Outcome.UNMATCHED
            event.outcome_detail = "No payment of this business has that reference."
        else:
            event.attempt = attempt
            try:
                with transaction.atomic():
                    after = check_now(
                        attempt, source=PaymentAttempt.Source.SIGNED_WEBHOOK, force=True
                    )
            except Exception:  # the raw event is kept; the till and scheduled checks go on
                logger.exception("payment webhook %s: processing failed", event.pk)
                event.outcome_detail = "Processing failed; the payment is checked again later."
                event.save(update_fields=["attempt", "outcome_detail"])
                return
            agrees = {"succeeded": Status.SUCCEEDED, "failed": Status.FAILED}[parsed.says]
            if after.status == agrees:
                event.outcome = Outcome.PROCESSED
                event.outcome_detail = f"The server check agreed: {after.status}."
            else:
                event.outcome = Outcome.CHECK_DISAGREED
                event.outcome_detail = (
                    f"The webhook said {parsed.says}; the server check says {after.status}. "
                    "The server check counts."
                )
    event.processed_at = timezone.now()
    event.save(update_fields=["attempt", "outcome", "outcome_detail", "processed_at"])


def find_account_for_webhook(provider, account_id):
    """Platform code: the webhook arrives without a signed-in person or a business."""
    with platform_scope():
        account = ProviderAccount.all_tenants.filter(pk=account_id, provider=provider).first()
    if account is None or providers.get(provider) is None:
        raise NotFoundError()
    return account


# ---------------------------------------------------------------- reconciliation (step 6.5)

ATTACH = "payments.payment.attach"
MAX_SETTLEMENT_DAYS = 366


@transaction.atomic
def attach_to_sale(attempt_id, *, sale_id, receipt_no, actor, reason):
    """A manager says which sale a payment that was not used paid for (§5.5). The sale's own
    records are not changed: this only links the payment to it, with the reason, audited."""
    attempt = PaymentAttempt.objects.select_for_update().filter(pk=attempt_id).first()
    if attempt is None or not check(
        actor, ATTACH, branch_id=attempt.branch_id, register_id=attempt.register_id
    ):
        raise NotFoundError("No such payment.")
    reason = " ".join(str(reason or "").split())
    if not reason:
        raise DomainError(
            "Say why this payment belongs to the sale.",
            code="validation_error",
            extra={"field": "reason"},
        )
    if attempt.status != Status.SUCCEEDED:
        raise ConflictError(
            "Only a payment the provider confirmed can be attached to a sale.",
            code="payment_not_paid",
            extra={"status": attempt.status},
        )
    if attempt.used_sale_id:
        raise ConflictError("This payment is already on a sale.", code="payment_already_used")
    before = _snapshot(attempt)
    attempt.used_sale_id = sale_id
    attempt.used_at = timezone.now()
    attempt.attached_by = actor
    attempt.attach_reason = reason[:200]
    attempt.save()
    audit.record(
        action="payments.attached",
        target_type="payments.paymentattempt",
        target_id=attempt.pk,
        actor=actor,
        branch=attempt.branch_id,
        before=before,
        after={**_snapshot(attempt), "receipt_no": receipt_no},
        reason=attempt.attach_reason,
    )
    return attempt


def _settlement_state(settlement, items):
    currency = settlement.currency
    return {
        "status": settlement.status,
        "settled_at": settlement.settled_at.isoformat() if settlement.settled_at else None,
        "gross_amount": format_money(settlement.gross_amount, settlement.currency),
        "fees": format_money(settlement.fees, settlement.currency),
        "net_amount": format_money(settlement.net_amount, settlement.currency),
        "payments": sorted(
            (i["reference"], i["provider_reference"], format_money(i["amount"], currency))
            for i in items
        ),
    }


@transaction.atomic
def fetch_settlements(*, actor, since, until):
    """Copy what each provider account says it paid out between the dates (§5.5). A settlement
    already copied is updated only if the provider changed it, and that change is audited.
    Returns {"new", "changed", "unchanged", "errors": [messages]}."""
    if until < since:
        since, until = until, since
    if (until - since).days >= MAX_SETTLEMENT_DAYS:
        raise DomainError("Fetch at most 366 days at a time.", code="period_too_long")
    counts = {"new": 0, "changed": 0, "unchanged": 0, "errors": []}
    now = timezone.now()
    for account in ProviderAccount.objects.order_by("created_at"):
        adapter = providers.get(account.provider)
        try:
            creds = _credentials(account)
        except DomainError:
            creds = None
        if adapter is None or creds is None:
            counts["errors"].append(f"{account.display_name}: its keys cannot be read.")
            continue
        try:
            found = adapter.settlements(account, creds, since=since, until=until)
        except providers.ProviderUnavailable as exc:
            counts["errors"].append(
                f"{account.display_name}: could not reach the provider ({exc})."
            )
            continue
        for data in found:
            _store_settlement(account, data, now, counts, actor)
    audit.record(
        action="payments.settlements_fetched",
        target_type="payments.providersettlement",
        actor=actor,
        after={
            "from": since.isoformat(),
            "to": until.isoformat(),
            "new": counts["new"],
            "changed": counts["changed"],
            "unchanged": counts["unchanged"],
        },
    )
    return counts


def _store_settlement(account, data, now, counts, actor):
    from .models import ProviderSettlement, SettlementItem

    items = [
        {
            "reference": (i.reference or "")[:100],
            "provider_reference": (i.provider_reference or "")[:100],
            "amount": i.amount,
            "fee": i.fee,
        }
        for i in data.items
    ]
    values = {
        "provider": account.provider,
        "status": (data.status or "")[:40],
        "settled_at": data.settled_at,
        "currency": data.currency,
        "gross_amount": data.gross_amount,
        "fees": data.fees,
        "net_amount": data.net_amount,
        "payment_count": len(items),
    }
    settlement = ProviderSettlement.objects.filter(
        account=account, settlement_id=data.settlement_id
    ).first()
    if settlement is not None:
        old_items = list(
            settlement.items.values("reference", "provider_reference", "amount", "fee")
        )
        before = _settlement_state(settlement, old_items)
        probe = ProviderSettlement(**values)
        if _settlement_state(probe, items) == before:
            counts["unchanged"] += 1
            return
        for key, value in values.items():
            setattr(settlement, key, value)
        settlement.fetched_at = now
        settlement.save()
        settlement.items.all().delete()
        counts["changed"] += 1
        changed = True
    else:
        settlement = ProviderSettlement.objects.create(
            account=account, settlement_id=data.settlement_id[:100], fetched_at=now, **values
        )
        before = None
        counts["new"] += 1
        changed = False
    attempts = {
        a.reference: a.pk
        for a in PaymentAttempt.objects.filter(
            account=account, reference__in=[i["reference"] for i in items if i["reference"]]
        )
    }
    SettlementItem.objects.bulk_create(
        [
            SettlementItem(
                tenant_id=settlement.tenant_id,
                settlement=settlement,
                attempt_id=attempts.get(i["reference"]),
                **i,
            )
            for i in items
        ]
    )
    if changed:
        audit.record(
            action="payments.settlement_changed",
            target_type="payments.providersettlement",
            target_id=settlement.pk,
            actor=actor,
            before=before,
            after=_settlement_state(settlement, items),
            reason=f"The provider changed settlement {settlement.settlement_id}.",
        )


# ---------------------------------------------------------------- at the till (step 6.3)


def till_gateway(membership, device):
    """The /me section the till caches: whether it may offer Request payment (§5.3 step 1),
    and how. None when the plan, the account or the permission says no."""
    if not subscriptions.feature(ENTITLEMENT):
        return None
    account = active_account()
    if account is None:
        return None
    adapter = providers.get(account.provider)
    if adapter is None:
        return None
    where = (
        {"branch_id": device.register.branch_id, "register_id": device.register_id}
        if device is not None and device.register_id
        else {}
    )
    if not check(membership, USE, **where):
        return None
    return {
        "provider": account.provider,
        "name": adapter.name,
        "mode": account.mode,
        "channels": {k: list(v) for k, v in adapter.channels.items()},
        "needs_email": adapter.needs_email,
        "link_methods": list(adapter.link_methods),
        "till_timeout_seconds": int(TILL_TIMEOUT.total_seconds()),
    }


NOTICE_DAYS = 7


def account_notice(membership, device):
    """The /me section for owners: the latest change to the payment account in the last week
    (connected, keys replaced, turned on or off), with who made it. Read from the audit log,
    which cannot be edited, so a change made with a stolen session is still shown to the
    real owner. None when there was none, or for anyone who cannot manage the account."""
    from apps.audit.models import AuditEvent

    if not check(membership, "payments.account.manage"):
        return None
    since = timezone.now() - timedelta(days=NOTICE_DAYS)
    event = (
        AuditEvent.objects.filter(
            action__in=("payments.account_connected", "payments.account_changed"),
            occurred_at__gte=since,
        )
        .order_by("-occurred_at")
        .first()
    )
    if event is None:
        return None
    after = event.after or {}
    if event.action == "payments.account_connected":
        what = "connected"
    elif after.get("keys_replaced"):
        what = "keys_replaced"
    else:
        what = "changed"
    from apps.accounts.models import Membership

    who = Membership.objects.filter(pk=event.actor_membership_id).select_related("user").first()
    return {
        "what": what,
        "at": event.occurred_at.isoformat(),
        "by": who.user.display_name if who else "",
        "by_me": bool(who and who.pk == membership.pk),
        "mode": after.get("mode", ""),
    }


@transaction.atomic
def use_for_sale(attempt_id, *, sale_id, receipt_no, amount, currency, channel, actor=None):
    """A sale arrived saying a tender was paid by this provider payment (§5.3, on sync).

    Returns (attempt, problem). The payment counts only if it belongs to this business, the
    provider confirmed it, for this amount and currency, the tender is the way of paying it
    was asked for (`channel`), and no other sale has used it. If
    not, `problem` says why and nothing is changed: the sale keeps the tender as recorded and
    a manager is told (`payment_unverified`). Using it again for the same sale is fine.
    """
    attempt = PaymentAttempt.objects.select_for_update().filter(pk=attempt_id).first()
    if attempt is None:
        return None, "No payment through the provider has that id in this business."
    if attempt.status != Status.SUCCEEDED:
        return attempt, f"The provider has not confirmed this payment (it is {attempt.status})."
    paid_with = attempt.paid_method or ("" if attempt.channel == LINK else attempt.channel)
    if paid_with != channel:
        return attempt, (
            f"The customer paid by {paid_with or 'a way the provider did not say'}, not {channel}."
        )
    if attempt.confirmed_amount != amount or attempt.confirmed_currency != currency:
        return attempt, (
            f"The provider confirmed {format_money(attempt.confirmed_amount, currency)} "
            f"{attempt.confirmed_currency}, not {format_money(amount, currency)} {currency}."
        )
    if attempt.used_sale_id and str(attempt.used_sale_id) != str(sale_id):
        return attempt, "Another sale already used this payment."
    if attempt.used_sale_id:
        return attempt, ""
    before = _snapshot(attempt)
    attempt.used_sale_id = sale_id
    attempt.used_at = timezone.now()
    attempt.save(update_fields=["used_sale_id", "used_at", "updated_at"])
    audit.record(
        action="payments.used",
        target_type="payments.paymentattempt",
        target_id=attempt.pk,
        actor=actor,
        device=attempt.device_id,
        branch=attempt.branch_id,
        before=before,
        after={**_snapshot(attempt), "used_sale_id": str(sale_id), "receipt_no": receipt_no},
    )
    return attempt, ""


# ---------------------------------------------------------------- refunds (step 6.4)

REFUND_MANAGE = "payments.refund.manage"
RefundStatus = ProviderRefund.Status
# The provider is still working on these: the server keeps asking (or sending).
REFUND_OPEN = (RefundStatus.TO_SEND, RefundStatus.PENDING, RefundStatus.NEEDS_ATTENTION)
# These never use up any of the payment.
REFUND_NOT_COUNTED = (RefundStatus.FAILED, RefundStatus.CANCELLED)
REFUND_ACTIONS = {
    RefundStatus.PENDING: "payments.refund_sent",
    RefundStatus.NEEDS_ATTENTION: "payments.refund_needs_attention",
    RefundStatus.PROCESSED: "payments.refunded",
    RefundStatus.FAILED: "payments.refund_failed",
}


def refundable(attempt):
    """What of a confirmed payment can still be refunded through the provider."""
    if attempt.status != Status.SUCCEEDED or attempt.confirmed_amount is None:
        return Decimal(0)
    taken = sum(
        (
            r.amount
            for r in ProviderRefund.objects.filter(attempt=attempt).exclude(
                status__in=REFUND_NOT_COUNTED
            )
        ),
        Decimal(0),
    )
    return max(attempt.confirmed_amount - taken, Decimal(0))


def _refund_snapshot(refund):
    return {
        "status": refund.status,
        "amount": format_money(refund.amount, refund.currency),
        "currency": refund.currency,
        "payment_reference": refund.attempt.reference,
        "reference": refund.reference,
        "provider_refund_id": refund.provider_refund_id,
        "sale_id": str(refund.sale_id) if refund.sale_id else None,
        "source": refund.source,
    }


def _record_refund(action, refund, *, actor=None, before=None, reason=""):
    audit.record(
        action=action,
        target_type="payments.providerrefund",
        target_id=refund.pk,
        actor=actor,
        branch=refund.branch_id,
        before=before,
        after=_refund_snapshot(refund),
        reason=reason,
    )


def _send_after_commit(refund):
    """Send once the records are saved; the server check and `check_payments` retry it."""
    tenant_id, refund_id = current_tenant_id(), refund.pk

    def send():
        try:
            with tenant_context(tenant_id):
                advance_refund(refund_id, force=True)
        except Exception:  # kept as to_send: the next check sends it
            logger.exception("refund %s: sending failed", refund_id)

    transaction.on_commit(send)


def _new_refund(attempt, *, source, amount, reason, actor, approved, **links):
    refund = ProviderRefund.objects.create(
        attempt=attempt,
        account_id=attempt.account_id,
        provider=attempt.provider,
        reference=f"acr_{uuid.uuid4().hex}",
        source=source,
        status=RefundStatus.TO_SEND if approved else RefundStatus.AWAITING_APPROVAL,
        message="" if approved else "Waiting for a manager to approve it.",
        amount=amount,
        currency=attempt.currency,
        reason=reason[:200],
        branch_id=attempt.branch_id,
        requested_by=actor,
        requested_at=timezone.now(),
        **links,
    )
    _record_refund("payments.refund_requested", refund, actor=actor, reason=refund.reason)
    if approved:
        _send_after_commit(refund)
    return refund


def refund_for_reversal(
    attempt_id,
    *,
    sale_id,
    reversal_id,
    sale_refund_id,
    method,
    amount,
    reason,
    actor,
    approved,
    approval_ids,
):
    """A void or return at a till chose "Refund through <provider>" (§5.4). Called while the
    reversal is recorded (sync). Returns (refund, problem): with a problem nothing is sent,
    the reversal is still recorded, and a manager is told to refund it another way.

    Sent only when `approved` (the approval rules the void or return went through were met);
    otherwise it waits for a manager's approval."""
    attempt = PaymentAttempt.objects.select_for_update().filter(pk=attempt_id).first()
    if attempt is None:
        return None, "No payment through the provider has that id in this business."
    if attempt.status != Status.SUCCEEDED:
        return None, f"The payment is {attempt.status}, not confirmed by the provider."
    if str(attempt.used_sale_id or "") != str(sale_id):
        return None, "That payment was not used for this sale."
    paid_with = attempt.paid_method or ("" if attempt.channel == LINK else attempt.channel)
    if paid_with != method:
        return None, f"The customer paid by {paid_with or 'another way'}, not {method}."
    left = refundable(attempt)
    if amount > left:
        return None, (
            f"Only {format_money(left, attempt.currency)} of that payment can still be "
            "refunded through the provider."
        )
    refund = _new_refund(
        attempt,
        source=ProviderRefund.Source.REVERSAL,
        amount=amount,
        reason=reason,
        actor=actor,
        approved=approved,
        sale_id=sale_id,
        reversal_id=reversal_id,
        sale_refund_id=sale_refund_id,
        approval_ids=approval_ids,
    )
    return refund, ""


def _may_manage(actor, branch_id):
    return check(actor, REFUND_MANAGE, branch_id=branch_id)


@transaction.atomic
def refund_not_used(attempt_id, *, amount, reason, actor):
    """A manager refunds a payment that is on no sale (§5.5): the customer paid but the sale
    was finished another way. The manager's own decision is the approval; audited."""
    attempt = PaymentAttempt.objects.select_for_update().filter(pk=attempt_id).first()
    if attempt is None or not _may_manage(actor, attempt.branch_id):
        raise NotFoundError("No such payment.")
    reason = " ".join(str(reason or "").split())
    if not reason:
        raise DomainError(
            "Say why the money goes back.", code="validation_error", extra={"field": "reason"}
        )
    if attempt.status != Status.SUCCEEDED:
        raise ConflictError(
            "Only a payment the provider confirmed can be refunded through it.",
            code="payment_not_paid",
            extra={"status": attempt.status},
        )
    if attempt.used_sale_id:
        raise ConflictError(
            "This payment is on a sale: refund it with a void or return at the till.",
            code="payment_already_used",
        )
    amount = validate_money(amount, attempt.currency)
    left = refundable(attempt)
    if amount <= 0 or amount > left:
        raise DomainError(
            f"Refund more than zero and at most {format_money(left, attempt.currency)}.",
            code="invalid_amount",
            extra={"field": "amount", "refundable": format_money(left, attempt.currency)},
        )
    refund = _new_refund(
        attempt,
        source=ProviderRefund.Source.NOT_USED,
        amount=amount,
        reason=reason,
        actor=actor,
        approved=True,
        approved_by=actor,
    )
    return refund


def _locked_refund(refund_id, actor):
    refund = (
        ProviderRefund.objects.select_for_update().select_related("attempt").filter(pk=refund_id)
    ).first()
    if refund is None or not _may_manage(actor, refund.branch_id):
        raise NotFoundError("No such refund.")
    return refund


@transaction.atomic
def approve_refund(refund_id, *, actor):
    """A manager approves a refund the void or return did not have approval for. Never the
    person who asked for it."""
    refund = _locked_refund(refund_id, actor)
    if refund.status != RefundStatus.AWAITING_APPROVAL:
        raise ConflictError(
            "This refund is not waiting for approval.",
            code="refund_not_awaiting",
            extra={"status": refund.status},
        )
    if refund.requested_by_id == actor.pk:
        raise DomainError("Someone else must approve a refund you asked for.", code="self_approval")
    before = _refund_snapshot(refund)
    refund.status = RefundStatus.TO_SEND
    refund.approved_by = actor
    refund.message = ""
    refund.save()
    _record_refund("payments.refund_approved", refund, actor=actor, before=before)
    _send_after_commit(refund)
    return refund


@transaction.atomic
def cancel_refund(refund_id, *, actor, note):
    """A manager closes a refund that will not go through the provider: not approved, or
    failed and dealt with another way. It is never shown as refunded."""
    refund = _locked_refund(refund_id, actor)
    note = " ".join(str(note or "").split())
    if not note:
        raise DomainError(
            "Say what happens instead (for example: refunded in cash).",
            code="validation_error",
            extra={"field": "note"},
        )
    if refund.status not in (RefundStatus.AWAITING_APPROVAL, RefundStatus.FAILED):
        raise ConflictError(
            "Only a refund waiting for approval or one that failed can be closed here.",
            code="refund_not_closable",
            extra={"status": refund.status},
        )
    before = _refund_snapshot(refund)
    refund.status = RefundStatus.CANCELLED
    refund.decided_by = actor
    refund.decision_note = note[:200]
    refund.finished_at = refund.finished_at or timezone.now()
    refund.save()
    _record_refund("payments.refund_cancelled", refund, actor=actor, before=before, reason=note)
    return refund


def _apply_refund_result(refund, result):
    before = _refund_snapshot(refund)
    old = refund.status
    if result.provider_refund_id:
        refund.provider_refund_id = result.provider_refund_id
    if result.data:
        refund.provider_data = {**(refund.provider_data or {}), **result.data}
    if result.message:
        refund.message = result.message[:200]
    new = {
        "pending": RefundStatus.PENDING,
        "needs_attention": RefundStatus.NEEDS_ATTENTION,
        "processed": RefundStatus.PROCESSED,
        "failed": RefundStatus.FAILED,
        "not_found": RefundStatus.TO_SEND,  # never received: sent again (same reference)
    }.get(result.status, old)
    if new == RefundStatus.NEEDS_ATTENTION:
        refund.message = (
            "The provider needs the customer's bank account to finish this refund: complete "
            "it in the provider's dashboard."
        )
    refund.status = new
    if new in (RefundStatus.PROCESSED, RefundStatus.FAILED) and not refund.finished_at:
        refund.finished_at = timezone.now()
    refund.save()
    if new != old and new in REFUND_ACTIONS:
        _record_refund(REFUND_ACTIONS[new], refund, before=before, reason=refund.message)


@transaction.atomic
def advance_refund(refund_id, *, force=False):
    """Send a refund that is approved but not yet accepted by the provider, or ask the
    provider where one it accepted stands. Returns the refund as it now is."""
    frozen = _frozen(current_tenant_id())  # before the row lock, as check_now does
    refund = ProviderRefund.objects.select_for_update().select_related("attempt").get(pk=refund_id)
    if frozen or refund.status not in REFUND_OPEN:
        return refund
    now = timezone.now()
    sending = refund.status == RefundStatus.TO_SEND
    if (
        not force
        and not sending
        and refund.last_checked_at
        and now - refund.last_checked_at < MIN_CHECK_INTERVAL
    ):
        return refund
    if not sending:
        refund.last_checked_at = now
        refund.check_count += 1
    account = ProviderAccount.objects.get(pk=refund.account_id)
    adapter = _provider(account.provider)
    credentials = _credentials(account)
    try:
        if sending:
            refund.sent_at = refund.sent_at or now
            result = adapter.refund(refund, refund.attempt, credentials)
        else:
            result = adapter.check_refund(refund, credentials)
    except providers.ProviderUnavailable as exc:
        logger.warning("refund %s: provider unavailable: %s", refund.reference, exc)
        refund.message = f"Could not reach {adapter.name}; trying again."
        refund.save()
        return refund
    _apply_refund_result(refund, result)
    return refund


def refunds_due(limit=500):
    """Every refund still being sent or processed (`manage check_payments`)."""
    counts = {}
    due = ProviderRefund.objects.filter(status__in=REFUND_OPEN).order_by("requested_at")
    for refund in due[:limit]:
        try:
            after = advance_refund(refund.pk, force=True)
        except DomainError as exc:
            logger.warning("refund %s: %s", refund.reference, exc)
            after = refund
        counts[after.status] = counts.get(after.status, 0) + 1
    return counts


def _process_refund_event(event, parsed):
    """A refund webhook only prompts the server to ask about our refunds of that payment."""
    attempt = PaymentAttempt.objects.filter(
        account_id=event.account_id, reference=parsed.reference
    ).first()
    open_refunds = (
        list(ProviderRefund.objects.filter(attempt=attempt, status__in=REFUND_OPEN))
        if attempt
        else []
    )
    event.attempt = attempt
    if attempt is None:
        event.outcome = Outcome.UNMATCHED
        event.outcome_detail = "No payment of this business has that reference."
    elif not open_refunds:
        event.outcome = Outcome.IGNORED
        event.outcome_detail = "No refund of that payment is still open."
    else:
        states = []
        for refund in open_refunds:
            try:
                with transaction.atomic():
                    states.append(advance_refund(refund.pk, force=True).status)
            except Exception:
                logger.exception("refund webhook %s: processing failed", event.pk)
                states.append("unchanged")
        event.outcome = Outcome.PROCESSED
        event.outcome_detail = f"Refunds checked with the provider: {', '.join(states)}."[:300]
    event.processed_at = timezone.now()
    event.save(update_fields=["attempt", "outcome", "outcome_detail", "processed_at"])
