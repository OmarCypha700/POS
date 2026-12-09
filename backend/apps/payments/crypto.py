"""Provider keys at rest (doc 21 §5.2, exit criterion 8).

Encrypted with PAYMENTS_KEY or, when that is not set, the server's SECRET_KEY (on a local
server, the key file kept with the database). A lost or changed key means the owner enters
the provider keys again; no payment record is lost.
"""

import base64
import hashlib
import json

from cryptography.fernet import Fernet, InvalidToken
from django.conf import settings


def _fernet():
    key = getattr(settings, "PAYMENTS_KEY", "") or settings.SECRET_KEY
    # A different derivation from two-step sign-in's, so the two never share a key.
    digest = hashlib.sha256(b"acpos-payments:" + key.encode()).digest()
    return Fernet(base64.urlsafe_b64encode(digest))


def encrypt(credentials: dict) -> str:
    return _fernet().encrypt(json.dumps(credentials, sort_keys=True).encode()).decode()


def decrypt(stored: str):
    """The credentials, or None when the key has changed since they were saved."""
    try:
        return json.loads(_fernet().decrypt(stored.encode()).decode())
    except (InvalidToken, ValueError):
        return None
