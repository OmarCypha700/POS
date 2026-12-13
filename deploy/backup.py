"""Nightly backups and restore checks for the installations on this server (step 8.6,
ADR-056, doc 24 §5.5): the dedicated customers' Docker stacks, and the shared cloud
installed directly on Ubuntu by host.py (ADR-060).

    python3 backup.py run SLUG [--dry-run]         back up, copy off the server, keep 7/4/6
    python3 backup.py drill SLUG [--dry-run]       restore the newest off-server copy into a
                                                   scratch database and check its totals
    python3 backup.py drill-due [--dry-run]        the month's restore checks (see due())
    python3 backup.py purge SLUG --confirm SLUG    delete all of a removed customer's backups
    python3 backup.py status [SLUG]

The dump is made and sealed by a short job that alone gets BACKUP_KEY: the customer's own
container (`backup`), or, for the shared cloud, a systemd-run job as the service user (see
host.job). This script never holds that key: it moves sealed files only. The off-server copy goes to
S3-compatible storage through rclone, configured in /srv/acpos/secrets/backup-storage.env
(mode 600; see backup-storage.env.example). Results go to
/srv/acpos/backups/<slug>/status/status.json, which the customer's backend reports at its
daily check-in, so the control centre sees a late backup or a failed check.

Standard library only (Python 3.11+), plus provision.py and host.py beside it.
"""

import argparse
import json
import math
import os
import re
import shlex
import subprocess
import sys
from datetime import UTC, datetime
from pathlib import Path

HERE = Path(__file__).resolve().parent
sys.path.insert(0, str(HERE))
import host  # noqa: E402
import provision  # noqa: E402

DEFAULT_ROOT = Path("/srv/acpos")
REMOTE = "acposbk"  # rclone remote, defined by RCLONE_CONFIG_ACPOSBK_* in the storage file
RETENTION = {"daily": 7, "weekly": 4, "monthly": 6}  # D8-5, until S12 sets it per plan
LOCAL_KEEP = 2  # newest sealed backups also kept on the VPS, for a quick restore
DRILL_EVERY_DAYS = 90  # every customer at least once a quarter
STAMP = re.compile(r"^(acpos-backup-(\d{8})-(\d{6})-\d+)\.(dump\.sealed|json\.sealed|info\.json)$")
PARTS = ("dump.sealed", "json.sealed", "info.json")


class BackupFailed(RuntimeError):
    pass


# ---- Pure rules (tested on any PC) ------------------------------------------------------


def backup_times(names):
    """{backup name: its time} for every complete backup (all three files) in `names`."""
    found = {}
    for name in names:
        match = STAMP.match(name)
        if match:
            found.setdefault(match.group(1), set()).add(match.group(4))
    return {
        stem: datetime.strptime(stem[13:28], "%Y%m%d-%H%M%S").replace(tzinfo=UTC)
        for stem, parts in found.items()
        if parts == set(PARTS)
    }


def to_keep(times, retention=RETENTION):
    """Which backups to keep: the newest of each of the last 7 days, 4 ISO weeks and 6
    months that have one. The newest backup is always kept."""
    newest_first = sorted(times, key=times.get, reverse=True)
    keep = set(newest_first[:1])
    periods = {
        "daily": lambda t: t.date(),
        "weekly": lambda t: t.isocalendar()[:2],
        "monthly": lambda t: (t.year, t.month),
    }
    for kind, period in periods.items():
        seen = []
        for stem in newest_first:
            key = period(times[stem])
            if key not in seen:
                seen.append(key)
                if len(seen) > retention[kind]:
                    break
                keep.add(stem)
    return keep


def due(statuses, today):
    """The slugs whose restore check is due this month: every one never checked or last
    checked DRILL_EVERY_DAYS or more ago, and at least a third of all, oldest check first.
    Run monthly, that checks a sample each month and everyone each quarter."""

    def last(slug):
        moment = _moment((statuses.get(slug) or {}).get("last_drill_at"))
        return moment or datetime.min.replace(tzinfo=UTC)

    ordered = sorted(statuses, key=lambda s: (last(s), s))
    overdue = [s for s in ordered if (today - last(s)).days >= DRILL_EVERY_DAYS]
    share = math.ceil(len(ordered) / 3)
    return overdue + [s for s in ordered if s not in overdue][: max(0, share - len(overdue))]


def _moment(value):
    try:
        moment = datetime.fromisoformat(str(value).replace("Z", "+00:00"))
    except ValueError:
        return None
    return moment if moment.tzinfo else None


def _now():
    return datetime.now(UTC)


def _iso(moment):
    return moment.astimezone(UTC).strftime("%Y-%m-%dT%H:%M:%SZ")


# ---- Running things ---------------------------------------------------------------------


class Runner:
    """Runs commands and touches files; a dry run only prints. Tests swap `call`."""

    def __init__(self, dry_run=False, env=None, out=print):
        self.dry_run, self.env, self.out = dry_run, env or {}, out

    def call(self, argv, input=None):
        result = subprocess.run(  # noqa: S603 - fixed argument lists, no shell
            argv,
            input=input,
            capture_output=True,
            text=True,
            check=False,
            env={**os.environ, **self.env},
        )
        return result.returncode, result.stdout, result.stderr

    def run(self, argv, input=None, *, reads=False):
        """Run and return stdout. In a dry run, print it instead; commands that only read
        (listings) still run, so the dry run shows real names."""
        text = shlex.join(str(a) for a in argv) + ("  < (input hidden)" if input else "")
        if self.dry_run and not reads:
            self.out(f"    {text}")
            return ""
        code, stdout, stderr = self.call([str(a) for a in argv], input)
        if code != 0:
            raise BackupFailed((stderr or stdout).strip()[-1500:] or f"exit {code}")
        return stdout

    def write_json(self, path, data):
        if self.dry_run:
            self.out(f"    write {path}")
            return
        path.parent.mkdir(parents=True, exist_ok=True)
        temp = path.with_name(path.name + ".new")
        temp.write_text(json.dumps(data, indent=2) + "\n", encoding="utf-8")
        os.replace(temp, path)

    def remove(self, path):
        if self.dry_run:
            self.out(f"    delete {path}")
        elif path.is_dir():
            for child in sorted(path.rglob("*"), key=lambda p: len(p.parts), reverse=True):
                child.rmdir() if child.is_dir() else child.unlink()
            path.rmdir()
        else:
            path.unlink(missing_ok=True)

    def move(self, source, target):
        if self.dry_run:
            self.out(f"    move {source} -> {target}")
            return
        target.parent.mkdir(parents=True, exist_ok=True)
        os.replace(source, target)


def storage_env(root):
    """The rclone settings for off-server storage, from the storage file."""
    path = root / "secrets" / "backup-storage.env"
    if not path.is_file():
        raise BackupFailed(f"Off-server storage isn't set up: {path} is missing.")
    values = {}
    for line in path.read_text(encoding="utf-8").splitlines():
        line = line.strip()
        if line and not line.startswith("#") and "=" in line:
            key, value = line.split("=", 1)
            values[key.strip()] = value.strip()
    if (
        not values.get("ACPOS_BACKUP_BUCKET")
        or f"RCLONE_CONFIG_{REMOTE.upper()}_TYPE" not in values
    ):
        raise BackupFailed(f"{path} needs ACPOS_BACKUP_BUCKET and the RCLONE_CONFIG_ settings.")
    return values


class Customer:
    def __init__(self, root, slug, bucket=""):
        if not provision.render.SLUG.match(slug or ""):
            raise BackupFailed(f"Not a customer name: {slug!r}")
        self.slug, self.root = slug, root
        self.folder = root / "customers" / slug
        self.files = root / "backups" / slug / "files"
        self.status_file = root / "backups" / slug / "status" / "status.json"
        self.remote = f"{REMOTE}:{bucket}/{slug}"
        self.names = provision.names(slug)
        # Installed directly (ADR-060): host.json names this installation, no compose file.
        self.native = native_slug(root) == slug

    def compose(self, *args):
        return ["docker", "compose", "-f", str(self.folder / "compose.yml"), *args]

    def _native_job(self, argv, **env):
        return host.job(
            self.root,
            argv,
            env_files=("runtime.env", "migrate.env", "backup.env"),
            env={"BACKUP_WORK_DIR": self.files / "work", **env},
            writable=[self.files],
        )

    def backup_argv(self):
        if self.native:
            return self._native_job(["backup_hosted", "--dir", self.files / "new"])
        return self.compose("run", "--rm", "-T", "backup")

    def drill_argv(self, stem):
        if self.native:
            dump = self.files / "drill" / f"{stem}.dump.sealed"
            return self._native_job(["backup_drill", dump], ACPOS_RESTORE_CHECK="1")
        return self.compose(
            "run", "--rm", "-T", "-e", "ACPOS_RESTORE_CHECK=1", "backup",
            "python", "manage.py", "backup_drill", f"/backups/drill/{stem}.dump.sealed",
        )  # fmt: skip

    def psql_argv(self):
        return host.psql_argv() if self.native else provision._psql("").argv

    def status(self):
        try:
            return json.loads(self.status_file.read_text(encoding="utf-8"))
        except (OSError, ValueError):
            return {}


def _record(runner, customer, **changes):
    runner.write_json(customer.status_file, {**customer.status(), **changes})


def run_backup(customer, runner):
    """Back up one customer, copy it off the server and apply the retention."""
    new, kept = customer.files / "new", customer.files / "kept"
    where = "by its own job" if customer.native else "in its own container"
    runner.out(f"[1/4] Back up {customer.slug} (sealed {where})")
    output = runner.run(customer.backup_argv())
    info = json.loads(output.strip().splitlines()[-1]) if output.strip() else {}
    runner.out("[2/4] Copy it off the server")
    if runner.dry_run:
        runner.out(f"    rclone copy {new} {customer.remote}")
    else:
        for path in sorted(new.iterdir()):
            runner.run(["rclone", "copyto", path, f"{customer.remote}/{path.name}"])
            runner.move(path, kept / path.name)
    runner.out(f"[3/4] Keep {RETENTION['daily']} daily, {RETENTION['weekly']} weekly and "
               f"{RETENTION['monthly']} monthly off the server, {LOCAL_KEEP} here")  # fmt: skip
    listing = runner.run(["rclone", "lsf", customer.remote], reads=True).split()
    remote_times = backup_times(listing)
    for stem in sorted(set(remote_times) - to_keep(remote_times)):
        for part in PARTS:
            runner.run(["rclone", "deletefile", f"{customer.remote}/{stem}.{part}"])
    local = backup_times(p.name for p in kept.glob("*")) if kept.is_dir() else {}
    for stem in sorted(local, key=local.get, reverse=True)[LOCAL_KEEP:]:
        for part in PARTS:
            runner.remove(kept / f"{stem}.{part}")
    runner.out("[4/4] Record it")
    _record(
        runner,
        customer,
        last_backup_at=info.get("created_at") or _iso(_now()),
        last_backup_bytes=info.get("sealed_bytes"),
        last_backup_error="",
    )
    return info


def drill_sql(customer, create):
    n = customer.names
    db = f"{n['database']}_drill"
    lines = [f'DROP DATABASE IF EXISTS "{db}" WITH (FORCE);']
    if create:
        lines += [
            f'CREATE DATABASE "{db}" OWNER "{n["migrate_role"]}";',
            f'REVOKE ALL ON DATABASE "{db}" FROM PUBLIC;',
            f'GRANT CONNECT, TEMPORARY ON DATABASE "{db}" TO "{n["migrate_role"]}";',
        ]
    return "\n".join(lines) + "\n"


def run_drill(customer, runner):
    """Restore the newest off-server copy into a scratch database and check it."""
    work = customer.files / "drill"
    runner.out(f"[1/4] Fetch {customer.slug}'s newest off-server backup")
    times = backup_times(runner.run(["rclone", "lsf", customer.remote], reads=True).split())
    if not times and not runner.dry_run:
        raise BackupFailed(f"No complete backup of {customer.slug} off the server.")
    stem = max(times, key=times.get) if times else "acpos-backup-<newest>"
    for part in ("dump.sealed", "json.sealed"):
        runner.run(
            ["rclone", "copyto", f"{customer.remote}/{stem}.{part}", work / f"{stem}.{part}"]
        )
    result = {}
    try:
        runner.out("[2/4] Make an empty scratch database")
        runner.run(customer.psql_argv(), drill_sql(customer, True))
        runner.out("[3/4] Restore into it and compare the business totals")
        output = runner.run(customer.drill_argv(stem))
        result = json.loads(output.strip().splitlines()[-1]) if output.strip() else {}
    finally:
        runner.out("[4/4] Remove the scratch database and the fetched copy")
        runner.run(customer.psql_argv(), drill_sql(customer, False))
        runner.remove(work)
    _record(
        runner,
        customer,
        last_drill_at=_iso(_now()),
        last_drill_ok=bool(result.get("ok", runner.dry_run)),
        last_drill_seconds=result.get("seconds"),
        last_drill_backup=stem,
    )
    return result


def purge(customer, runner):
    """All of a removed customer's backups, off the server and here."""
    runner.out(f"Delete every backup of {customer.slug}")
    runner.run(["rclone", "purge", customer.remote])
    runner.remove(customer.root / "backups" / customer.slug)


def native_slug(root):
    """The installation host.py set up on this server (ADR-060), if any."""
    try:
        return json.loads((Path(root) / "host.json").read_text(encoding="utf-8")).get("slug")
    except (OSError, ValueError, AttributeError):
        return None


def customers(root):
    folder = root / "customers"
    stacks = (
        [p.name for p in folder.iterdir() if (p / "compose.yml").is_file()]
        if folder.is_dir()
        else []
    )
    native = native_slug(root)
    return sorted({*stacks, *([native] if native else [])})


def main(argv=None, *, runner_class=Runner, out=print):
    parser = argparse.ArgumentParser(description=__doc__.split("\n\n")[0])
    parser.add_argument("action", choices=["run", "drill", "drill-due", "purge", "status"])
    parser.add_argument("slug", nargs="?")
    parser.add_argument("--dry-run", action="store_true")
    parser.add_argument("--root", type=Path, default=DEFAULT_ROOT)
    parser.add_argument("--confirm", help="purge only: the slug, typed again")
    args = parser.parse_args(argv)
    root = args.root
    if args.action == "status":
        for slug in [args.slug] if args.slug else customers(root):
            out(f"{slug}\t{json.dumps(Customer(root, slug).status())}")
        return 0
    if args.action in ("run", "drill", "purge") and not args.slug:
        out(f"Give the customer: backup.py {args.action} SLUG")
        return 2
    if args.action == "purge" and args.confirm != args.slug:
        out(f"Type --confirm {args.slug} to delete all its backups for good.")
        return 2
    try:
        env = storage_env(root)
        runner = runner_class(dry_run=args.dry_run, env=env, out=out)
        bucket = env["ACPOS_BACKUP_BUCKET"]
        if args.action == "drill-due":
            slugs = due({s: Customer(root, s).status() for s in customers(root)}, _now())
            out(f"Restore checks due: {', '.join(slugs) or 'none'}")
        else:
            slugs = [args.slug]
    except BackupFailed as exc:
        out(f"FAILED: {exc}")
        return 1
    failed = False
    for slug in slugs:
        customer = Customer(root, slug, bucket)
        try:
            if args.action == "run":
                run_backup(customer, runner)
            elif args.action == "purge":
                purge(customer, runner)
            else:
                result = run_drill(customer, runner)
                failed |= result.get("ok") is False
        except (BackupFailed, OSError, ValueError) as exc:
            failed = True
            out(f"FAILED ({slug}): {exc}")
            if args.action in ("run", "drill") and not args.dry_run:
                key = "last_backup_error" if args.action == "run" else "last_drill_error"
                extra = {}
                if args.action == "drill":
                    extra = {"last_drill_ok": False, "last_drill_at": _iso(_now())}
                _record(runner, customer, **{key: str(exc)[:500]}, **extra)
    out("Dry run: nothing was changed." if args.dry_run else ("Failed." if failed else "Done."))
    return 1 if failed else 0


if __name__ == "__main__":
    sys.exit(main())
