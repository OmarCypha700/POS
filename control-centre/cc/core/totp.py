"""Time-based one-time codes (RFC 6238, HMAC-SHA1, 30 seconds, 6 digits).

The codes authenticator apps show. Written here rather than added as a package: it is short,
and tests check it against the RFC's published values. For the control centre's staff only
(ADR-058); customer two-step sign-in stays paused.
"""

import base64
import hashlib
import hmac
import secrets
import struct
import time
from urllib.parse import quote, urlencode

STEP_SECONDS = 30
DIGITS = 6
# One step either side: a phone clock up to ~30 s out still works.
DRIFT_STEPS = 1
_now = time.time  # replaced in tests


def new_secret():
    """A fresh 160-bit secret, as the base32 text authenticator apps accept."""
    return base64.b32encode(secrets.token_bytes(20)).decode().rstrip("=")


def _key(secret):
    text = secret.replace(" ", "").upper()
    return base64.b32decode(text + "=" * (-len(text) % 8))


def code_at(secret, step, digits=DIGITS):
    digest = hmac.new(_key(secret), struct.pack(">Q", step), hashlib.sha1).digest()
    offset = digest[-1] & 0x0F
    number = struct.unpack(">I", digest[offset : offset + 4])[0] & 0x7FFFFFFF
    return str(number % 10**digits).zfill(digits)


def step_of(at=None):
    return int((_now() if at is None else at) // STEP_SECONDS)


def matching_step(secret, code, *, after_step=-1, at=None):
    """The time step `code` belongs to, or None. A step at or before `after_step` (the last
    one used) is refused, so a code can't be used twice."""
    code = (code or "").strip().replace(" ", "")
    if len(code) != DIGITS or not code.isdigit():
        return None
    now = step_of(at)
    for step in range(now - DRIFT_STEPS, now + DRIFT_STEPS + 1):
        if step > after_step and hmac.compare_digest(code_at(secret, step), code):
            return step
    return None


def setup_uri(secret, account, issuer="Alfa Calix Control Centre"):
    """The otpauth:// address an authenticator app can import."""
    label = quote(f"{issuer}:{account}")
    query = urlencode({"secret": secret, "issuer": issuer, "digits": DIGITS, "period": 30})
    return f"otpauth://totp/{label}?{query}"


def grouped(secret):
    """The secret in groups of four, easier to type into a phone."""
    return " ".join(secret[i : i + 4] for i in range(0, len(secret), 4))
