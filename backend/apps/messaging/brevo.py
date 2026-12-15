"""Brevo's transactional email and SMS API (doc 30, ADR-065). Read from developers.brevo.com on
15 December 2026:

- email: POST https://api.brevo.com/v3/smtp/email, header `api-key`, body sender/to/subject/
  textContent; 201 with a messageId;
- SMS: POST https://api.brevo.com/v3/transactionalSMS/send, body sender (11 letters or digits at
  most), recipient (country code, 6 to 15 digits), content, type "transactional"; 201.

The key comes only from the server's environment (BREVO_API_KEY). It is sent in one header and
never logged, stored, or put in an error."""

import json
import logging
import re
import urllib.error
import urllib.request

from django.conf import settings

log = logging.getLogger(__name__)

API = "https://api.brevo.com/v3"
TIMEOUT_SECONDS = 10


class Transient(Exception):
    """Try again later: the network, a busy provider, a rate limit."""


class Permanent(Exception):
    """Trying again will not help: a refused address, no credit, a bad key."""


def email_configured():
    return bool(settings.BREVO_API_KEY and settings.BREVO_SENDER_EMAIL)


def sms_configured():
    return bool(settings.BREVO_API_KEY and sms_sender())


def sms_sender():
    """The name an SMS comes from: letters and digits only, 11 at most (Brevo's rule)."""
    return re.sub(r"[^A-Za-z0-9]", "", settings.BREVO_SMS_SENDER or "")[:11]


def _post(path, payload):
    """One call to Brevo. Returns the JSON answer. Replaced in tests."""
    request = urllib.request.Request(  # noqa: S310  (the address is the fixed https API above)
        f"{API}{path}",
        data=json.dumps(payload).encode("utf-8"),
        headers={
            "api-key": settings.BREVO_API_KEY,
            "content-type": "application/json",
            "accept": "application/json",
        },
        method="POST",
    )
    try:
        with urllib.request.urlopen(request, timeout=TIMEOUT_SECONDS) as answer:  # noqa: S310
            return json.loads(answer.read() or b"{}")
    except urllib.error.HTTPError as error:
        code = error.code
        try:
            detail = json.loads(error.read() or b"{}").get("message", "")
        except ValueError:
            detail = ""
        message = f"Brevo answered {code}" + (f": {detail[:150]}" if detail else "")
        if code in (408, 425, 429) or code >= 500:
            raise Transient(message) from None
        raise Permanent(message) from None
    except (urllib.error.URLError, TimeoutError, OSError) as error:
        raise Transient(f"Could not reach Brevo ({type(error).__name__})") from None


def send_email(to, subject, text):
    """Returns Brevo's message id."""
    if not email_configured():
        raise Permanent("Email is not set up on this server")
    sender = {"email": settings.BREVO_SENDER_EMAIL}
    if settings.BREVO_SENDER_NAME:
        sender["name"] = settings.BREVO_SENDER_NAME[:70]
    answer = _post(
        "/smtp/email",
        {"sender": sender, "to": [{"email": to}], "subject": subject, "textContent": text},
    )
    return str(answer.get("messageId", ""))


def send_sms(to, text):
    """`to` with its country code, e.g. +233241234567. Returns Brevo's message id."""
    if not sms_configured():
        raise Permanent("SMS is not set up on this server")
    answer = _post(
        "/transactionalSMS/send",
        {
            "sender": sms_sender(),
            "recipient": to.lstrip("+"),
            "content": text,
            "type": "transactional",
        },
    )
    return str(answer.get("messageId", ""))
