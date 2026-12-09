"""The licence signing key (ADR-057). Only the control centre signs.

The key file (setting LICENCE_KEY_FILE, readable only by the service, never in a database or
in Git) holds one Ed25519 private key per line: `<kid>:<32-byte seed, base64>`. The last line
signs; the POS carries the matching public keys (`licence_key public` prints them).
"""

import base64
import json
import re
import secrets
from pathlib import Path

from cryptography.hazmat.primitives.asymmetric.ed25519 import Ed25519PrivateKey
from cryptography.hazmat.primitives.serialization import Encoding, PublicFormat
from django.conf import settings

_KID = re.compile(r"^[a-z0-9-]{1,32}$")


class SigningError(RuntimeError):
    pass


def b64url(data):
    return base64.urlsafe_b64encode(data).rstrip(b"=").decode()


def canonical(body):
    return json.dumps(body, sort_keys=True, separators=(",", ":"), ensure_ascii=False).encode()


def new_key_line(kid):
    if not _KID.match(kid):
        raise SigningError("Key ids are 1-32 lower-case letters, digits or dashes.")
    return f"{kid}:{base64.b64encode(secrets.token_bytes(32)).decode()}"


def parse_keys(text):
    keys = {}
    for number, raw in enumerate(text.splitlines(), 1):
        line = raw.strip()
        if not line or line.startswith("#"):
            continue
        kid, _, encoded = line.partition(":")
        try:
            seed = base64.b64decode(encoded, validate=True)
        except ValueError:
            seed = b""
        if not _KID.match(kid) or len(seed) != 32:
            raise SigningError(f"Line {number} of the licence key file is not `<kid>:<seed>`.")
        if kid in keys:
            raise SigningError(f"Key id {kid} appears twice in the licence key file.")
        keys[kid] = Ed25519PrivateKey.from_private_bytes(seed)
    if not keys:
        raise SigningError("The licence key file has no keys.")
    return keys


def keys():
    path = getattr(settings, "LICENCE_KEY_FILE", "")
    if not path:
        raise SigningError("LICENCE_KEY_FILE is not set.")
    try:
        text = Path(path).read_text(encoding="ascii")
    except OSError as exc:
        raise SigningError(f"The licence key file can't be read: {exc.strerror}.") from None
    return parse_keys(text)


def public_keys():
    """{kid: raw public key, base64} for every key in the file: what the POS ships."""
    return {
        kid: base64.b64encode(
            key.public_key().public_bytes(Encoding.Raw, PublicFormat.Raw)
        ).decode()
        for kid, key in keys().items()
    }


def sign(body):
    """The licence document {format, kid, body, sig} for `body` (a dict)."""
    all_keys = keys()
    kid = list(all_keys)[-1]
    data = canonical(body)
    return {
        "format": 1,
        "kid": kid,
        "body": b64url(data),
        "sig": b64url(all_keys[kid].sign(data)),
    }
