"""Encrypted backup files for hosted installations (step 8.6, ADR-056).

A dump is sealed with AES-256-GCM before it leaves the customer's container, in 1 MiB
chunks so a large dump never has to fit in memory. The key comes from the customer's own
backup key (BACKUP_KEY, kept in the control centre's vault), through HKDF with a random salt
per file, so no two files share a key.

    ACPOSBK1 | salt (16) | records...
    record = flag (1: 0 more, 1 last) | length (4, big-endian) | ciphertext with GCM tag

Each record's nonce is its number and its flag, and the header is authenticated with every
record. Changing, reordering, dropping or adding a record, or cutting the file short, is
detected: opening fails rather than giving back part of a backup.
"""

import os
import struct

from cryptography.exceptions import InvalidTag
from cryptography.hazmat.primitives import hashes
from cryptography.hazmat.primitives.ciphers.aead import AESGCM
from cryptography.hazmat.primitives.kdf.hkdf import HKDF

MAGIC = b"ACPOSBK1"
SALT_BYTES = 16
CHUNK = 1 << 20
SUFFIX = ".sealed"
_RECORD = struct.Struct(">BI")


class SealError(ValueError):
    pass


def _key(secret, salt):
    if not isinstance(secret, str) or len(secret) < 43:
        raise SealError("The backup key is missing or too short.")
    hkdf = HKDF(algorithm=hashes.SHA256(), length=32, salt=salt, info=b"acpos-backup-v1")
    return AESGCM(hkdf.derive(secret.encode()))


def _nonce(number, last):
    return number.to_bytes(11, "big") + (b"\x01" if last else b"\x00")


def seal(source, target, secret):
    """Write `source` (a path) to `target`, sealed. Returns the sealed size."""
    salt = os.urandom(SALT_BYTES)
    header = MAGIC + salt
    aead = _key(secret, salt)
    with open(source, "rb") as src, open(target, "wb") as out:
        out.write(header)
        number, chunk = 0, src.read(CHUNK)
        while True:
            following = src.read(CHUNK)
            last = not following
            data = aead.encrypt(_nonce(number, last), chunk, header)
            out.write(_RECORD.pack(1 if last else 0, len(data)) + data)
            if last:
                break
            number, chunk = number + 1, following
    return os.path.getsize(target)


def open_sealed(source, target, secret):
    """Write the original of `source` to `target`. Raises SealError if anything is wrong;
    the partial output is then deleted."""
    try:
        with open(source, "rb") as src, open(target, "wb") as out:
            header = src.read(len(MAGIC) + SALT_BYTES)
            if len(header) != len(MAGIC) + SALT_BYTES or not header.startswith(MAGIC):
                raise SealError("This is not a sealed backup.")
            aead = _key(secret, header[len(MAGIC) :])
            number = 0
            while True:
                head = src.read(_RECORD.size)
                if len(head) != _RECORD.size:
                    raise SealError("The backup is cut short.")
                flag, length = _RECORD.unpack(head)
                if flag not in (0, 1) or length > CHUNK + 16:
                    raise SealError("The backup is damaged.")
                data = src.read(length)
                if len(data) != length:
                    raise SealError("The backup is cut short.")
                try:
                    out.write(aead.decrypt(_nonce(number, flag == 1), data, header))
                except InvalidTag:
                    raise SealError("Wrong key, or the backup was changed or damaged.") from None
                if flag == 1:
                    break
                number += 1
            if src.read(1):
                raise SealError("The backup has extra data after its end.")
    except SealError:
        os.remove(target)
        raise
