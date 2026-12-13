"""Local server backups (step 4B.1, doc 07 §7): a PostgreSQL dump of the whole database,
with a small file beside it holding its checksum and the business totals at that moment.

Restoring checks the checksum first, keeps a backup of what is there now, restores, and
then compares the totals with those recorded at backup time, so a restore can be proved
complete. Nothing is overwritten without that safety copy.
"""

import glob
import hashlib
import json
import os
import shutil
import subprocess
from pathlib import Path

from django.conf import settings
from django.db import connection, connections, transaction
from django.utils import timezone

from apps.organisations.models import Tenant

from .package import database_totals

PREFIX = "acpos-"
FORMAT = "acpos-local-backup"


class BackupError(Exception):
    pass


def pg_tool(name):
    """pg_dump / pg_restore: from PG_BIN, the PATH, or the newest Windows install."""
    folder = getattr(settings, "PG_BIN", "")
    candidates = [str(Path(folder) / f"{name}.exe"), str(Path(folder) / name)] if folder else []
    candidates.append(shutil.which(name) or "")
    candidates += sorted(
        glob.glob(f"C:/Program Files/PostgreSQL/*/bin/{name}.exe"),
        key=lambda p: int(Path(p).parent.parent.name.split(".")[0] or 0),
        reverse=True,
    )
    for path in candidates:
        if path and Path(path).is_file():
            return path
    raise BackupError(f"Cannot find {name}. Set PG_BIN to PostgreSQL's bin folder.")


def _connection_args():
    db = connection.settings_dict
    if connection.vendor != "postgresql":
        raise BackupError("Backups need PostgreSQL.")
    args = ["-h", db.get("HOST") or "localhost", "-p", str(db.get("PORT") or 5432)]
    if db.get("USER"):
        args += ["-U", db["USER"]]
    env = {**os.environ, "PGPASSWORD": db.get("PASSWORD") or ""}  # never on the command line
    return args, env, db["NAME"]


def _sha256(path):
    digest = hashlib.sha256()
    with open(path, "rb") as f:
        for chunk in iter(lambda: f.read(1 << 20), b""):
            digest.update(chunk)
    return digest.hexdigest()


def _totals():
    from apps.platform_core.context import tenant_context

    result = {}
    for tenant in Tenant.objects.order_by("id"):
        with tenant_context(tenant.id):
            result[str(tenant.id)] = database_totals(tenant.id)
    return result


def _run(cmd, env):
    # A fixed argument list (no shell) and a tool path found by pg_tool(): nothing untrusted.
    done = subprocess.run(cmd, env=env, capture_output=True, text=True, check=False)  # noqa: S603
    if done.returncode != 0:
        raise BackupError((done.stderr or done.stdout).strip()[-2000:])


def backup(folder=None, *, keep=None, label="backup"):
    """Dump the database into `folder`, record its checksum and totals, then keep only the
    newest `keep` regular backups. Returns the dump's path."""
    folder = Path(folder or settings.BACKUP_DIR)
    folder.mkdir(parents=True, exist_ok=True)
    args, env, name = _connection_args()
    stamp = timezone.now().strftime("%Y%m%d-%H%M%S-%f")
    path = folder / f"{PREFIX}{label}-{stamp}.dump"
    # Tills may be selling during a nightly backup. The totals and the dump are taken from
    # one snapshot of the database, so they describe exactly the same data.
    with transaction.atomic():
        with connection.cursor() as cursor:
            cursor.execute("SET TRANSACTION ISOLATION LEVEL REPEATABLE READ")
            cursor.execute("SELECT pg_export_snapshot()")
            snapshot = cursor.fetchone()[0]
        totals = _totals()
        cmd = [pg_tool("pg_dump"), *args, "-d", name, "-Fc", f"--snapshot={snapshot}"]
        _run([*cmd, "-f", str(path)], env)
    _run([pg_tool("pg_restore"), "--list", str(path)], env)  # the file can be read back
    meta = {
        "format": FORMAT,
        "database": name,
        "created_at": timezone.now().isoformat(),
        "sha256": _sha256(path),
        "size": path.stat().st_size,
        "totals": totals,
    }
    path.with_suffix(".json").write_text(json.dumps(meta, indent=2, default=str))
    if keep:
        prune(folder, keep)
    return path


def backups(folder=None, label="backup"):
    """Regular backups in `folder`, newest first."""
    folder = Path(folder or settings.BACKUP_DIR)
    found = [p for p in folder.glob(f"{PREFIX}{label}-*.dump") if p.with_suffix(".json").exists()]
    return sorted(found, key=lambda p: p.name, reverse=True)


def prune(folder, keep):
    """Delete regular backups beyond the newest `keep`. Safety copies made before a restore
    are never deleted here."""
    removed = []
    for old in backups(folder)[keep:]:
        old.unlink()
        old.with_suffix(".json").unlink(missing_ok=True)
        removed.append(old)
    return removed


def other_connections():
    """Sessions on this database other than ours: the server must be stopped to restore."""
    with connection.cursor() as cursor:
        cursor.execute(
            "SELECT count(*) FROM pg_stat_activity WHERE datname = current_database() "
            "AND pid <> pg_backend_pid()"
        )
        return cursor.fetchone()[0]


def read_meta(path):
    path = Path(path)
    meta_path = path.with_suffix(".json")
    if not path.is_file() or not meta_path.is_file():
        raise BackupError(f"{path.name} or its .json file is missing.")
    meta = json.loads(meta_path.read_text())
    if meta.get("format") != FORMAT:
        raise BackupError(f"{meta_path.name} is not a backup made by this system.")
    if _sha256(path) != meta["sha256"]:
        raise BackupError(f"{path.name} is damaged: its checksum does not match.")
    return meta


def restore(path, folder=None):
    """Replace the database with the backup at `path`. Returns (safety copy, problems);
    no problems means every business's totals equal those recorded at backup time."""
    meta = read_meta(path)
    if other_connections():
        raise BackupError("Stop the local server first: something else is using the database.")
    safety = backup(folder or Path(path).parent, label="before-restore")
    args, env, name = _connection_args()
    connections.close_all()
    _run(
        [
            pg_tool("pg_restore"),
            *args,
            "-d",
            name,
            "--clean",
            "--if-exists",
            "--no-owner",
            "--single-transaction",
            str(path),
        ],
        env,
    )
    return safety, compare_totals(_totals(), meta["totals"])


def compare_totals(found, recorded):
    """Problems, one per business whose totals differ from those recorded at backup time."""
    return [
        f"business {tenant}: totals differ from the backup"
        for tenant in sorted(set(found) | set(recorded))
        if json.loads(json.dumps(found.get(tenant), default=str)) != recorded.get(tenant)
    ]
