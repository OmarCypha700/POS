"""Time-based one-time codes (RFC 6238 over RFC 4226), on the standard library only (D-P8).

6 digits, 30-second steps, HMAC-SHA1: what every authenticator app uses by default. Tested
against the RFC's published vectors (tests/test_two_step.py)."""

import base64
import hashlib
import hmac
import secrets
import struct
import time
from urllib.parse import quote, urlencode

STEP_SECONDS = 30
DIGITS = 6
DRIFT_STEPS = 1  # one step either side, for a phone or server clock a little off


def new_secret():
    """A random 160-bit secret, in the base32 form authenticator apps take."""
    return base64.b32encode(secrets.token_bytes(20)).decode("ascii")


def _key(secret):
    secret = secret.replace(" ", "").upper()
    return base64.b32decode(secret + "=" * (-len(secret) % 8))


def hotp(key, counter, digits=DIGITS):
    """RFC 4226: the code for one counter value, from the raw key bytes."""
    mac = hmac.new(key, struct.pack(">Q", counter), hashlib.sha1).digest()
    offset = mac[-1] & 0x0F
    number = struct.unpack(">I", mac[offset : offset + 4])[0] & 0x7FFFFFFF
    return str(number % 10**digits).zfill(digits)


def step_at(when=None):
    return int((time.time() if when is None else when) // STEP_SECONDS)


def code_at(secret, when=None):
    return hotp(_key(secret), step_at(when))


def match(secret, code, *, after_step=None, when=None):
    """The step `code` belongs to (now, or one step either side), or None. A step at or
    before `after_step` (the last one used) is refused, so a code cannot be used twice."""
    code = (code or "").strip().replace(" ", "")
    if len(code) != DIGITS or not code.isdigit():
        return None
    key = _key(secret)
    now = step_at(when)
    for step in range(now - DRIFT_STEPS, now + DRIFT_STEPS + 1):
        if after_step is not None and step <= after_step:
            continue
        if hmac.compare_digest(hotp(key, step), code):
            return step
    return None


def provisioning_uri(secret, *, account, issuer):
    """The otpauth:// link a QR code carries (Key Uri Format)."""
    label = quote(f"{issuer}:{account}")
    query = urlencode({"secret": secret, "issuer": issuer, "digits": DIGITS, "period": 30})
    return f"otpauth://totp/{label}?{query}"
