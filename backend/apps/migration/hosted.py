"""Backups of a hosted installation (step 8.6, ADR-056).

Runs inside the customer's own container, as the migration role (the table owner, which
row-level security doesn't hide rows from). The VPS's `deploy/backup.py` starts it each
night, copies the sealed files off the server and keeps the retention. The VPS never holds
the key, so it can't read a backup; neither can the storage provider.

    acpos-backup-<stamp>.dump.sealed   the pg_dump, sealed (apps.migration.sealed)
    acpos-backup-<stamp>.json.sealed   its checksum and business totals, sealed
    acpos-backup-<stamp>.info.json     time and sizes only, for the VPS (nothing private)

The restore check (`drill`) opens a backup into an empty scratch database and compares the
business totals with those recorded when it was taken.
"""

import json
import tempfile
import time
from pathlib import Path

from django.conf import settings
from django.db import connection, connections

from . import backups, sealed

LABEL = "backup"
DRILL_SUFFIX = "_drill"


class HostedBackupError(Exception):
    pass


def _secret():
    secret = getattr(settings, "BACKUP_KEY", "")
    if not secret:
        raise HostedBackupError("BACKUP_KEY is not set: this installation can't seal backups.")
    return secret


def backup(folder):
    """Dump, seal and describe one backup in `folder`. Returns the info written beside it.
    The plain dump exists only until it is sealed."""
    folder = Path(folder)
    secret = _secret()
    dump = backups.backup(folder, label=LABEL)
    meta = dump.with_suffix(".json")
    try:
        sealed_dump = dump.with_name(dump.name + sealed.SUFFIX)
        sealed_meta = meta.with_name(meta.name + sealed.SUFFIX)
        sealed.seal(dump, sealed_dump, secret)
        sealed.seal(meta, sealed_meta, secret)
        recorded = json.loads(meta.read_text())
    finally:
        dump.unlink(missing_ok=True)
        meta.unlink(missing_ok=True)
    info = {
        "format": "acpos-hosted-backup",
        "name": dump.stem,
        "created_at": recorded["created_at"],
        "dump_bytes": recorded["size"],
        "sealed_bytes": sealed_dump.stat().st_size,
        "businesses": len(recorded["totals"]),
    }
    dump.with_name(dump.stem + ".info.json").write_text(json.dumps(info, indent=2))
    return info


def _empty_database():
    with connection.cursor() as cursor:
        cursor.execute(
            "SELECT count(*) FROM information_schema.tables WHERE table_schema = 'public'"
        )
        return cursor.fetchone()[0] == 0


def drill(sealed_dump):
    """Open a sealed backup into this (empty, scratch) database and check it. Returns
    {"ok", "problems", "seconds", "businesses"}. Refuses to run on any database whose name
    doesn't end in _drill, so it can never touch a live one."""
    started = time.monotonic()
    sealed_dump = Path(sealed_dump)
    name = connection.settings_dict["NAME"]
    if connection.vendor != "postgresql" or not str(name).endswith(DRILL_SUFFIX):
        raise HostedBackupError(f"The restore check runs only on a *{DRILL_SUFFIX} database.")
    if not _empty_database():
        raise HostedBackupError(f"{name} is not empty: make a new scratch database.")
    secret = _secret()
    sealed_meta = sealed_dump.with_name(sealed_dump.name.replace(".dump.", ".json."))
    work_dir = getattr(settings, "BACKUP_WORK_DIR", None)
    if work_dir:
        Path(work_dir).mkdir(parents=True, exist_ok=True)
    with tempfile.TemporaryDirectory(dir=work_dir) as work:
        dump, meta = Path(work) / "backup.dump", Path(work) / "backup.json"
        try:
            sealed.open_sealed(sealed_dump, dump, secret)
            sealed.open_sealed(sealed_meta, meta, secret)
        except (sealed.SealError, OSError) as exc:
            raise HostedBackupError(f"Can't open the backup: {exc}") from None
        recorded = json.loads(meta.read_text())
        if backups._sha256(dump) != recorded["sha256"]:
            raise HostedBackupError("The dump's checksum doesn't match its record.")
        args, env, db = backups._connection_args()
        connections.close_all()
        restore = [backups.pg_tool("pg_restore"), *args, "-d", db, "--no-owner"]
        try:
            backups._run([*restore, "--single-transaction", "--exit-on-error", str(dump)], env)
        except backups.BackupError as exc:
            raise HostedBackupError(f"pg_restore failed: {exc}") from None
    problems = backups.compare_totals(backups._totals(), recorded["totals"])
    return {
        "ok": not problems,
        "problems": problems,
        "seconds": round(time.monotonic() - started, 1),
        "businesses": len(recorded["totals"]),
    }
