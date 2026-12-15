"""Queueing and sending emails and SMS (doc 30, ADR-065).

Nothing here sends while a request is open: `queue` only writes a row, in the caller's
transaction; `deliver_due` (run by the `send_messages` command) sends. With no Brevo key on the
server the channel is off, nothing is queued, and the in-app bell is the only alert."""

import logging
from datetime import timedelta

from django.conf import settings
from django.utils import timezone

from apps.platform_core.context import platform_scope
from apps.platform_core.policy import check

from . import brevo
from .models import OutboundMessage

log = logging.getLogger(__name__)

# Minutes to wait after each failed try; after the last the message is given up.
BACKOFF_MINUTES = (1, 5, 30, 120, 360)


def channel_on(channel):
    return brevo.email_configured() if channel == "email" else brevo.sms_configured()


def _sms_sent_today_count():
    since = timezone.now().replace(hour=0, minute=0, second=0, microsecond=0)
    return OutboundMessage.objects.filter(channel="sms", created_at__gte=since).count()


def queue(*, channel, kind, to, body, key, subject=""):
    """Put one message in the outbox for the business in context. Returns it, or None when the
    channel is off, there is no address, it was queued already, or the day's SMS limit is
    reached. Never raises for those."""
    if not to or not channel_on(channel):
        return None
    if channel == "sms" and _sms_sent_today_count() >= settings.MESSAGING_SMS_DAILY_CAP:
        log.warning("SMS limit for today reached; message %s not queued", kind)
        return None
    message, created = OutboundMessage.objects.get_or_create(
        dedupe_key=key,
        defaults={
            "channel": channel,
            "kind": kind,
            "to": to,
            "subject": subject[:200],
            "body": body,
            "next_attempt_at": timezone.now(),
        },
    )
    return message if created else None


def _people_who_can(permission):
    from apps.accounts.models import Membership

    members = Membership.objects.filter(status=Membership.Status.ACTIVE).select_related("user")
    return [m for m in members if check(m, permission)]


def notify_people_who_can(permission, *, kind, event_id, subject, text):
    """Email and SMS everyone in the business who holds `permission`, once per event. Safe to
    call inside a transaction: any failure is logged and swallowed, never raised."""
    try:
        queued = 0
        for member in _people_who_can(permission):
            user = member.user
            base = f"{kind}:{event_id}:{member.pk}"
            if queue(
                channel="email",
                kind=kind,
                to=user.email,
                subject=subject,
                body=text,
                key=f"{base}:email",
            ):
                queued += 1
            if queue(channel="sms", kind=kind, to=user.phone, body=text, key=f"{base}:sms"):
                queued += 1
        return queued
    except Exception:
        log.exception("Could not queue %s messages", kind)
        return 0


def deliver_due(*, limit=50, now=None):
    """Send what is due, across every business. Returns {"sent": n, "failed": n, "waiting": n}.
    One message failing never stops the others."""
    now = now or timezone.now()
    done = {"sent": 0, "failed": 0, "waiting": 0}
    with platform_scope():
        due = list(
            OutboundMessage.all_tenants.filter(status="queued", next_attempt_at__lte=now).order_by(
                "next_attempt_at"
            )[:limit]
        )
        for message in due:
            outcome = _deliver(message, now)
            done[outcome] += 1
    return done


def _deliver(message, now):
    message.attempts += 1
    try:
        if message.channel == "email":
            message.provider_message_id = brevo.send_email(
                message.to, message.subject, message.body
            )
        else:
            message.provider_message_id = brevo.send_sms(message.to, message.body)
    except brevo.Permanent as error:
        message.status, message.error = "failed", str(error)[:300]
        outcome = "failed"
    except brevo.Transient as error:
        message.error = str(error)[:300]
        if message.attempts >= len(BACKOFF_MINUTES):
            message.status = "failed"
            outcome = "failed"
        else:
            message.next_attempt_at = now + timedelta(minutes=BACKOFF_MINUTES[message.attempts - 1])
            outcome = "waiting"
    else:
        message.status, message.sent_at, message.error = "sent", now, ""
        outcome = "sent"
    message.save()
    return outcome
