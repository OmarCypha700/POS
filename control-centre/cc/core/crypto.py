"""Encryption of stored secrets with a key kept outside the database (ADR-058).

The key file (setting VAULT_KEY_FILE, readable only by the service) holds one key per line:
`<key id>:<32 random bytes, base64>`. The last line is the current key; older lines stay so
old values can still be read until `vault_key rotate` re-encrypts them.

Values are sealed with AES-256-GCM. The associated data names what the value is for (for
example `installation:<id>:db_password`), so a sealed value copied onto another record or
field will not open.
"""

import base64
import re
import secrets
from pathlib import Path

from cryptography.exceptions import InvalidTag
from cryptography.hazmat.primitives.ciphers.aead import AESGCM
from django.conf import settings

_KEY_ID = re.compile(r"^[a-z0-9-]{1,32}$")
_NONCE_BYTES = 12


class VaultError(RuntimeError):
    """The key file is missing or wrong, or a sealed value can't be opened."""


def new_key_line(key_id):
    if not _KEY_ID.match(key_id):
        raise VaultError("Key ids are 1-32 lower-case letters, digits or dashes.")
    return f"{key_id}:{base64.b64encode(secrets.token_bytes(32)).decode()}"


def parse_keys(text):
    keys = {}
    for number, raw in enumerate(text.splitlines(), 1):
        line = raw.strip()
        if not line or line.startswith("#"):
            continue
        key_id, _, encoded = line.partition(":")
        try:
            key = base64.b64decode(encoded, validate=True)
        except ValueError:
            key = b""
        if not _KEY_ID.match(key_id) or len(key) != 32:
            raise VaultError(f"Line {number} of the key file is not `<id>:<32 bytes base64>`.")
        if key_id in keys:
            raise VaultError(f"Key id {key_id} appears twice in the key file.")
        keys[key_id] = key
    if not keys:
        raise VaultError("The key file has no keys.")
    return keys


def keys():
    """{key id: key}, in file order; the last is the current one. Read on every use: the
    file is a few lines, and a key added or removed takes effect at once."""
    path = getattr(settings, "VAULT_KEY_FILE", "")
    if not path:
        raise VaultError("VAULT_KEY_FILE is not set.")
    try:
        text = Path(path).read_text(encoding="ascii")
    except OSError as exc:
        raise VaultError(f"The vault key file can't be read: {exc.strerror}.") from None
    return parse_keys(text)


def current_key_id():
    return list(keys())[-1]


def seal(plaintext, purpose):
    """(key id, sealed text) for `plaintext` (str), bound to `purpose`."""
    key_id = current_key_id()
    nonce = secrets.token_bytes(_NONCE_BYTES)
    sealed = AESGCM(keys()[key_id]).encrypt(nonce, plaintext.encode(), purpose.encode())
    return key_id, base64.b64encode(nonce + sealed).decode()


def open_sealed(key_id, sealed_text, purpose):
    key = keys().get(key_id)
    if key is None:
        raise VaultError(f"Key {key_id} is no longer in the key file.")
    raw = base64.b64decode(sealed_text)
    try:
        plain = AESGCM(key).decrypt(raw[:_NONCE_BYTES], raw[_NONCE_BYTES:], purpose.encode())
    except InvalidTag:
        raise VaultError("The value does not open: wrong key, or it was changed.") from None
    return plain.decode()
