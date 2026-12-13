"""The shared cloud, installed directly on Ubuntu without Docker (ADR-060).

On the build PC, pack a release (the backend, the built web app and these scripts):

    python deploy/host.py bundle --version 1.0.0 --out dist

On the server, as root. The first time, from the unpacked release; afterwards, from
/srv/acpos/current/deploy:

    manage.py host_spec SLUG --staff YOU | ssh SERVER sudo python3 \\
        /root/acpos/deploy/host.py setup --acme-email OPS@EXAMPLE --dry-run -
    python3 host.py setup    [--dry-run] --acme-email E [--updates-domain D] SPEC|-
    python3 host.py release  [--dry-run] acpos-1.0.0.tar.gz
    python3 host.py rollback [--dry-run] [--to 1.0.0]
    python3 host.py status
    python3 host.py manage COMMAND [ARGS]     (e.g. check_in; ARGS go to the command as typed)
    python3 host.py manage --as-owner remove_business|take_back [ARGS]   (moves, step 9.5)

- `setup` installs PostgreSQL 18, Caddy, rclone and Python's venv. It also:
  - makes the service user `acpos`, the folders, the database and its two roles;
  - writes the settings (mode 600, from the control centre's vault, as for step 8.5);
  - writes the API's systemd service and Caddy's configuration;
  - schedules the check-in, the nightly backup and the monthly restore check.

  It is safe to run again.
- `release` checks a bundle file by file against its manifest, then:
  1. unpacks it into releases/<version>/ and installs its locked packages (checksums required);
  2. updates the database as the migration role;
  3. switches the `current` link;
  4. restarts the API and waits until it answers.

  The previous releases stay for `rollback`.
- `rollback` switches back and restarts. It doesn't undo database changes: a release's
  migrations must work with the release before it.
- Every short job (migrations, backups, restore checks, the check-in) runs as `acpos`
  through systemd-run, with only the settings it needs. This replaces Docker's
  `compose run`: see backup.py.
- `--dry-run` checks everything and prints every step, file and command, then stops. No
  secret is ever printed.

Docker comes back later (ADR-060): this layout keeps its shape (the same settings files,
database roles, folders and backup job), so that move stays small.

Standard library only (Python 3.11+), plus render.py and provision.py beside it.
"""

import argparse
import hashlib
import http.client
import io
import json
import os
import re
import subprocess
import sys
import tarfile
import time
from dataclasses import dataclass
from datetime import UTC, datetime
from pathlib import Path, PurePosixPath

HERE = Path(__file__).resolve().parent
sys.path.insert(0, str(HERE))
import provision  # noqa: E402
import render  # noqa: E402
from provision import Delete, Run, SpecError, Step, StepFailed, Write  # noqa: E402

DEFAULT_ROOT = provision.DEFAULT_ROOT
CRON_DIR = provision.CRON_DIR
SYSTEMD_DIR = Path("/etc/systemd/system")
CADDY_DIR = Path("/etc/caddy")
USER = "acpos"
PORT = 8000
KEEP_RELEASES = 3  # the one in use and two to go back to
BUNDLE_FORMAT = 1
BUNDLE_PARTS = ("backend", "contracts", "deploy")  # plus frontend/, the built web app
SECRETS = (
    "secret_key",
    "mfa_key",
    "payments_key",
    "db_migrate_password",
    "db_runtime_password",
    "backup_key",
)
PACKAGES = ["postgresql-common", "caddy", "rclone", "python3-venv", "ca-certificates"]


class BundleError(ValueError):
    """The release bundle is refused: nothing was changed."""


# ---- Jobs: Docker's `compose run`, as systemd-run --------------------------------------


def job(root, argv, *, python=None, env_files=("runtime.env",), env=None, writable=()):
    """The command that runs `manage.py ARGV` once as the service user, with only the given
    settings files, and returns its output and exit code (--pipe --wait)."""
    root = Path(root)
    release = root / "current"
    python = python or release / "venv" / "bin" / "python"
    workdir = Path(python).parent.parent.parent / "backend"
    props = [
        "NoNewPrivileges=yes",
        "ProtectSystem=strict",
        "ProtectHome=yes",
        "PrivateTmp=yes",
        f"WorkingDirectory={workdir}",
        *(f"EnvironmentFile={root / 'config' / name}" for name in env_files),
        *(f"ReadWritePaths={path}" for path in writable),
    ]
    settings = {"DJANGO_SETTINGS_MODULE": "config.settings.production", **(env or {})}
    return [
        "systemd-run", "--wait", "--pipe", "--quiet", "--collect",
        f"--uid={USER}", f"--gid={USER}",
        *(arg for prop in props for arg in ("-p", prop)),
        *(f"--setenv={key}={value}" for key, value in settings.items()),
        str(python), "manage.py", *[str(a) for a in argv],
    ]  # fmt: skip


# The only commands that run as the database's owner (step 9.5): they remove a business's
# ledgers, which the runtime role can't.
OWNER_COMMANDS = ("remove_business", "take_back")


def manage_job(root, command, *, as_owner=False):
    """`host.py manage`: the job, with the moves folder writable (packages are read from and
    written to it; the job sees neither /home nor /tmp)."""
    root = Path(root)
    moves = root / "moves"
    env_files = ("runtime.env",)
    if as_owner:
        if command[0] not in OWNER_COMMANDS:
            raise SpecError(f"Only {' and '.join(OWNER_COMMANDS)} run as the database's owner.")
        env_files = ("runtime.env", "migrate.env")
    return job(root, command, env_files=env_files, writable=[moves] if moves.is_dir() else [])


def psql_argv():
    """psql as the local PostgreSQL's own superuser (peer login: no password anywhere)."""
    return [
        "runuser",
        "-u",
        "postgres",
        "--",
        "psql",
        "-d",
        "postgres",
        "-v",
        "ON_ERROR_STOP=1",
        "-q",
    ]


def database_url(role, password, database):
    return f"postgres://{role}:{password}@127.0.0.1:5432/{database}"


# ---- The spec from the control centre (manage.py host_spec) ----------------------------


def _need(cond, message):
    if not cond:
        raise SpecError(message)


def check_host_spec(spec):
    """The rules of contracts/control-centre/host.v1.schema.json, by hand."""
    _need(isinstance(spec, dict), "The spec is not a JSON object.")
    _need(spec.get("format") == 1, "Unknown spec format (expected 1).")
    _need(spec.get("kind") == "host", "This is not a shared-cloud spec (manage.py host_spec).")
    inst = spec.get("installation") or {}
    _need(inst.get("deployment") == "shared", "Only the shared cloud is set up with host.py.")
    _need(render.SLUG.match(str(inst.get("slug", ""))), "installation.slug is not valid.")
    _need(render.DOMAIN.match(str(inst.get("domain", ""))), "installation.domain is not valid.")
    _need(
        re.match(r"^[A-Za-z0-9_-]{3,64}$", str(inst.get("id", ""))), "installation.id is not valid."
    )
    secrets = spec.get("secrets") or {}
    for name in SECRETS:
        _need(re.match(r"^[A-Za-z0-9_-]{43,}$", secrets.get(name, "")), f"{name} is too weak.")
    _need(len({secrets[n] for n in SECRETS}) == len(SECRETS), "Each secret must be different.")
    _need(
        re.match(r"^cci_[A-Za-z0-9_-]{40,}$", secrets.get("check_in_token", "")),
        "check_in_token is not valid.",
    )
    _need(
        str(spec.get("control_centre_url", "")).startswith("https://"),
        "control_centre_url must be https.",
    )
    return spec


# ---- Setup ------------------------------------------------------------------------------


@dataclass
class Settings:
    """Where things go. Tests point these at a temporary folder."""

    root: Path = DEFAULT_ROOT
    cron_dir: Path = CRON_DIR
    systemd_dir: Path = SYSTEMD_DIR
    caddy_dir: Path = CADDY_DIR


def setup_plan(
    spec, where, *, acme_email, python="python3", updates_domain=None, packages=True, **limits
):
    check_host_spec(spec)
    inst, secrets = spec["installation"], spec["secrets"]
    slug, root = inst["slug"], where.root
    n = provision.names(slug)
    files = render.shared_files(
        slug=slug, domain=inst["domain"], root=root, acme_email=acme_email,
        updates_domain=updates_domain, **limits,
    )  # fmt: skip
    runtime_env = render.customer_env(
        slug=slug,
        domain=inst["domain"],
        deployment_mode="shared",
        installation_id=inst["id"],
        secrets=secrets,
        database_url=database_url(n["runtime_role"], secrets["db_runtime_password"], n["database"]),
        control_centre_url=spec["control_centre_url"],
        check_in_token=secrets["check_in_token"],
    )
    migrate_env = render.customer_migrate_env(
        slug=slug,
        database_url=database_url(n["migrate_role"], secrets["db_migrate_password"], n["database"]),
        runtime_role=n["runtime_role"],
    )
    backup_env = render.customer_backup_env(slug=slug, backup_key=secrets["backup_key"])
    host = {"slug": slug, "domain": inst["domain"], "installation": inst["id"], "python": python}
    backups = root / "backups" / slug
    here = root / "current" / "deploy"

    def log(tag):
        return f" 2>&1 | logger -t {tag}\n"

    cron = (
        "# Made by deploy/host.py (ADR-060). Do not edit: it is rewritten.\n"
        "SHELL=/bin/sh\nPATH=/usr/local/sbin:/usr/local/bin:/usr/sbin:/usr/bin:/sbin:/bin\n"
        f"17 3 * * * root python3 {here}/host.py manage --root {root} check_in{log('acpos')}"
        f"40 1 * * * root python3 {here}/backup.py run {slug} --root {root}{log('acpos-backup')}"
        f"10 4 1 * * root python3 {here}/backup.py drill-due --root {root}{log('acpos-backup')}"
    )
    plan = []
    if packages:
        apt = ["env", "DEBIAN_FRONTEND=noninteractive", "apt-get"]
        plan.append(
            Step(
                "Install PostgreSQL 18 (from PostgreSQL's own packages), Caddy, rclone and "
                "Python's venv",
                [
                    Run([*apt, "update"]),
                    Run([*apt, "install", "-y", "--no-install-recommends", *PACKAGES]),
                    Run(["/usr/share/postgresql-common/pgdg/apt.postgresql.org.sh", "-y"]),
                    Run(
                        [
                            *apt,
                            "install",
                            "-y",
                            "--no-install-recommends",
                            "postgresql-18",
                            "postgresql-client-18",
                        ]
                    ),
                ],
            )
        )
    plan += [
        Step(
            "Make the service user and the folders",
            [
                Run(
                    [
                        "useradd",
                        "--system",
                        "--home-dir",
                        "/nonexistent",
                        "--no-create-home",
                        "--shell",
                        "/usr/sbin/nologin",
                        USER,
                    ],
                    tolerate="already exists",
                ),  # fmt: skip
                Run(
                    [
                        "install",
                        "-d",
                        "-m",
                        "755",
                        str(root),
                        str(root / "releases"),
                        str(root / "updates"),
                    ]
                ),
                Run(["install", "-d", "-m", "700", str(root / "config"), str(root / "secrets")]),
                Run(["install", "-d", "-o", USER, "-g", USER, "-m", "700", str(backups / "files")]),
                # Where packages of a business being moved are put and written (step 9.5).
                Run(["install", "-d", "-o", USER, "-g", USER, "-m", "700", str(root / "moves")]),
                Run(["install", "-d", "-m", "755", str(backups / "status")]),
            ],
        ),
        Step(
            f"Make the database {n['database']} and its two roles (only reachable on this server)",
            [Run(psql_argv(), input=provision.create_database_sql(slug, secrets))],
        ),
        Step(
            "Write the settings (mode 600: read by systemd and the jobs, never by the API itself)",
            [
                Write(root / "config" / "runtime.env", runtime_env, 0o600, secret=True),
                Write(root / "config" / "migrate.env", migrate_env, 0o600, secret=True),
                Write(root / "config" / "backup.env", backup_env, 0o600, secret=True),
                Write(root / "host.json", json.dumps(host, indent=2) + "\n", 0o644),
            ],
        ),
        Step(
            "Write the API's service",
            [
                Write(where.systemd_dir / "acpos.service", files["systemd/acpos.service"]),
                Run(["systemctl", "daemon-reload"]),
                Run(["systemctl", "enable", "acpos.service"]),
            ],
        ),
        Step(
            "Set up Caddy (HTTPS certificates are fetched automatically)",
            [
                *(
                    Write(where.caddy_dir / path.removeprefix("caddy/"), text)
                    for path, text in files.items()
                    if path.startswith("caddy/")
                ),
                Run(
                    [
                        "caddy",
                        "validate",
                        "--config",
                        str(where.caddy_dir / "Caddyfile"),
                        "--adapter",
                        "caddyfile",
                    ]
                ),
                Run(["systemctl", "enable", "caddy"]),
                # The Caddyfile turns Caddy's admin API off, so a restart, not a reload.
                Run(["systemctl", "restart", "caddy"]),
            ],
        ),
        Step(
            "Schedule the daily check-in, the nightly backup and the monthly restore check",
            [Write(where.cron_dir / f"acpos-{slug}", cron)],
        ),
    ]
    return plan


# ---- Release bundles --------------------------------------------------------------------


def _sha256(data):
    return hashlib.sha256(data).hexdigest()


def _tracked(repo, part):
    """The files git would keep under `part`: tracked, plus new ones not ignored."""
    out = subprocess.run(  # noqa: S603  fixed arguments
        ["git", "-C", str(repo), "ls-files", "-co", "--exclude-standard", "--", part],  # noqa: S607
        capture_output=True, text=True, check=True,
    ).stdout  # fmt: skip
    return [line for line in out.splitlines() if line and (Path(repo) / line).is_file()]


def _left_out(path):
    """Not needed on the server: tests, local data and caches."""
    p = PurePosixPath(path)
    return (
        p.parts[:2] == ("backend", "tests")
        or "__pycache__" in p.parts
        or p.suffix in (".sqlite3", ".pyc")
        or p.name.startswith(("db.sqlite3", "demo.sqlite3"))
        or (len(p.parts) > 1 and p.parts[:2] == ("backend", "logs"))
    )


def make_bundle(repo, version, out_dir, *, list_files=_tracked):
    """acpos-<version>.tar.gz: backend/, contracts/, deploy/ and frontend/ (the built web
    app), with manifest.json listing every file's SHA-256."""
    if not render.VERSION.match(version or ""):
        raise BundleError(f"Not a version: {version!r} (give 1.2.3)")
    repo = Path(repo)
    web = repo / "frontend" / "out"
    if not (web / "index.html").is_file():
        raise BundleError(f"The web app isn't built: run npm run build in frontend/ ({web})")
    files = {}
    for part in BUNDLE_PARTS:
        for name in list_files(repo, part):
            name = name.replace("\\", "/")
            if not _left_out(name):
                files[name] = (repo / name).read_bytes()
    for path in sorted(web.rglob("*")):
        if path.is_file():
            files["frontend/" + path.relative_to(web).as_posix()] = path.read_bytes()
    files["backend/VERSION"] = (version + "\n").encode()
    manifest = {
        "format": BUNDLE_FORMAT,
        "version": version,
        "created_at": datetime.now(UTC).isoformat(timespec="seconds"),
        "files": {name: _sha256(data) for name, data in sorted(files.items())},
    }
    out_dir = Path(out_dir)
    out_dir.mkdir(parents=True, exist_ok=True)
    target = out_dir / f"acpos-{version}.tar.gz"
    with tarfile.open(target, "w:gz") as tar:
        for name, data in [
            ("manifest.json", json.dumps(manifest, indent=1).encode()),
            *sorted(files.items()),
        ]:
            info = tarfile.TarInfo(name)
            info.size, info.mode, info.mtime = len(data), 0o644, int(time.time())
            tar.addfile(info, io.BytesIO(data))
    return target, manifest


def read_bundle(path):
    """The bundle's manifest, after checking every file against it. Refuses anything that
    isn't a plain file inside the release (no links, no absolute paths, no '..')."""
    try:
        tar = tarfile.open(path, "r:gz")
    except (OSError, tarfile.TarError) as exc:
        raise BundleError(f"Can't open {path}: {exc}") from None
    with tar:
        members = tar.getmembers()
        seen = {}
        manifest = None
        for member in members:
            name = member.name
            pure = PurePosixPath(name)
            if not member.isfile() or pure.is_absolute() or ".." in pure.parts or "\\" in name:
                raise BundleError(f"Refused entry in the bundle: {name!r}")
            data = tar.extractfile(member).read()
            if name == "manifest.json":
                try:
                    manifest = json.loads(data)
                except ValueError:
                    raise BundleError("manifest.json is not JSON") from None
            else:
                seen[name] = _sha256(data)
    if not isinstance(manifest, dict) or manifest.get("format") != BUNDLE_FORMAT:
        raise BundleError("No manifest.json of a known format: not a release bundle")
    if not render.VERSION.match(str(manifest.get("version", ""))):
        raise BundleError("The manifest's version is not valid")
    listed = manifest.get("files") or {}
    if seen != listed:
        changed = sorted(set(seen) ^ set(listed) | {n for n in seen if listed.get(n) != seen[n]})
        raise BundleError(
            f"The bundle doesn't match its manifest (changed or damaged): {changed[:3]}"
        )
    for needed in (
        "backend/manage.py",
        "backend/requirements.lock",
        "frontend/index.html",
        "deploy/host.py",
    ):
        if needed not in listed:
            raise BundleError(f"The bundle has no {needed}")
    return manifest


@dataclass
class Unpack:
    bundle: Path
    target: Path

    def describe(self):
        return f"unpack {self.bundle.name} into {self.target}"


@dataclass
class WaitLocal:
    host: str  # the Host header Django accepts

    def describe(self):
        return f"wait until http://127.0.0.1:{PORT}/readyz answers 200 (up to 2 min)"


class HostRunner(provision.Runner):
    def unpack(self, action):
        temp = action.target.with_name(action.target.name + ".new")
        if temp.exists():
            self.delete(Delete(temp))
        temp.mkdir(parents=True)
        with tarfile.open(action.bundle, "r:gz") as tar:
            members = [m for m in tar.getmembers() if m.name != "manifest.json"]
            tar.extractall(temp, members=members, filter="data")  # noqa: S202  checked by read_bundle
        os.replace(temp, action.target)

    def wait_local(self, action):
        for _ in range(24):
            try:
                conn = http.client.HTTPConnection("127.0.0.1", PORT, timeout=4)
                conn.request("GET", "/readyz", headers={"Host": action.host})
                if conn.getresponse().status == 200:
                    return
            except OSError:
                pass
            time.sleep(5)
        raise StepFailed(f"The API didn't answer on 127.0.0.1:{PORT}. See: journalctl -u acpos")

    def do(self, action):
        if isinstance(action, Unpack):
            self.unpack(action)
        elif isinstance(action, WaitLocal):
            self.wait_local(action)
        else:
            super().do(action)


# ---- Releases ---------------------------------------------------------------------------


def history(root):
    path = Path(root) / "releases" / "HISTORY"
    if not path.is_file():
        return []
    return [line.strip() for line in path.read_text(encoding="utf-8").splitlines() if line.strip()]


def current_version(root):
    link = Path(root) / "current"
    return Path(os.readlink(link)).name if link.is_symlink() else None


def read_host(root):
    try:
        return json.loads((Path(root) / "host.json").read_text(encoding="utf-8"))
    except (OSError, ValueError):
        raise SpecError("This server isn't set up yet: run host.py setup first.") from None


def _switch(root, version, host):
    return [
        Step(
            f"Switch to {version}",
            [
                Run(["ln", "-sfn", str(root / "releases" / version), str(root / "current.new")]),
                Run(["mv", "-T", str(root / "current.new"), str(root / "current")]),
            ],
        ),
        Step(
            "Restart the API and wait until it answers",
            [Run(["systemctl", "restart", "acpos.service"]), WaitLocal(host["domain"])],
        ),
    ]


def release_plan(bundle, where, *, python=None):
    root = where.root
    host = read_host(root)
    manifest = read_bundle(bundle)
    version = manifest["version"]
    target = root / "releases" / version
    python = python or host.get("python") or "python3"
    venv_python = target / "venv" / "bin" / "python"
    past = history(root)
    if version == current_version(root):
        raise SpecError(f"{version} is already in use. Nothing to do.")
    plan = []
    if not (target / ".complete").is_file():
        plan += [
            Step(f"Unpack release {version}", [Unpack(Path(bundle), target)]),
            Step(
                "Install its Python packages (exact versions, checksums required)",
                [
                    Run([python, "-m", "venv", str(target / "venv")]),
                    Run(
                        [
                            str(target / "venv" / "bin" / "pip"),
                            "install",
                            "--require-hashes",
                            "--only-binary=:all:",
                            "-r",
                            str(target / "backend" / "requirements.lock"),
                        ]
                    ),  # fmt: skip
                    Run([str(venv_python), "-m", "compileall", "-q", str(target / "backend")]),
                    Run(["chown", "-R", "root:root", str(target)]),
                    Run(["chmod", "-R", "a+rX,go-w", str(target)]),
                    Write(target / ".complete", version + "\n"),
                ],
            ),
        ]
    plan.append(
        Step(
            "Update the database (as the migration role, which owns the tables)",
            [
                Run(
                    job(
                        root,
                        ["migrate", "--noinput"],
                        python=venv_python,
                        env_files=("runtime.env", "migrate.env"),
                    )
                )
            ],
        )
    )
    plan += _switch(root, version, host)
    kept = [v for v in past if v != version] + [version]
    old = kept[:-KEEP_RELEASES]
    plan.append(
        Step(
            "Record it, and remove releases older than the last three",
            [
                Write(root / "releases" / "HISTORY", "".join(v + "\n" for v in kept[-20:])),
                *(Delete(root / "releases" / v) for v in old),
            ],
        )
    )
    return plan, version


def rollback_plan(where, *, to=None):
    root = where.root
    host = read_host(root)
    now = current_version(root)
    past = [v for v in history(root) if (root / "releases" / v / ".complete").is_file()]
    if to is None:
        earlier = past[: past.index(now)] if now in past else past
        if not earlier:
            raise SpecError("There's no earlier release to go back to.")
        to = earlier[-1]
    if to == now:
        raise SpecError(f"{to} is already in use.")
    if to not in past:
        raise SpecError(
            f"{to} isn't a complete release on this server. Kept: {', '.join(past) or 'none'}"
        )
    return _switch(root, to, host), to


def status_lines(root):
    root = Path(root)
    host = read_host(root)
    now = current_version(root)
    lines = [
        f"Installation: {host['slug']} ({host['domain']})",
        f"In use: {now or 'no release yet'}",
    ]
    for version in history(root):
        mark = " (in use)" if version == now else ""
        complete = (root / "releases" / version / ".complete").is_file()
        lines.append(f"  release {version}{mark}{'' if complete else ' (incomplete)'}")
    status_file = root / "backups" / host["slug"] / "status" / "status.json"
    try:
        backup = json.loads(status_file.read_text(encoding="utf-8"))
    except (OSError, ValueError):
        backup = {}
    lines.append(f"Last backup: {backup.get('last_backup_at', 'none yet')}")
    drill = backup.get("last_drill_at")
    lines.append(
        f"Last restore check: {drill or 'none yet'}"
        + ("" if not drill else f" ({'passed' if backup.get('last_drill_ok') else 'FAILED'})")
    )
    return lines


# ---- Command line -----------------------------------------------------------------------


def _split_managed(argv):
    """(host.py's arguments, the command for manage.py). After `manage` and host.py's own
    options (--as-owner, --root), everything belongs to the command, exactly as typed:
    otherwise host.py would take the command's --dry-run for itself and run it for real."""
    if "manage" not in argv[:3]:
        return argv, []
    at = argv.index("manage") + 1
    while at < len(argv) and argv[at].startswith("-") and argv[at] != "--dry-run":
        at += 2 if argv[at] == "--root" else 1
    if argv[at : at + 1] == ["--dry-run"]:
        return argv, []  # refused below
    return argv[:at], argv[at:]


def main(
    argv=None, *, runner_class=HostRunner, stdin=None, out=print, where=None, run=subprocess.run
):
    parser = argparse.ArgumentParser(description=__doc__.split("\n\n")[0])
    parser.add_argument(
        "action", choices=["bundle", "setup", "release", "rollback", "status", "manage"]
    )
    parser.add_argument(
        "args", nargs="*", help="setup: SPEC|-; release: BUNDLE; manage: COMMAND ..."
    )
    parser.add_argument("--dry-run", action="store_true")
    parser.add_argument("--root", type=Path, default=DEFAULT_ROOT)
    parser.add_argument(
        "--python", help="the Python that makes each release's venv (ADR-060 D60-2)"
    )
    parser.add_argument("--acme-email", help="setup: the address for certificate notices")
    parser.add_argument("--updates-domain", help="setup: serve the desktop update feed here")
    parser.add_argument(
        "--no-packages", action="store_true", help="setup: the packages are installed"
    )
    parser.add_argument("--to", help="rollback: the version to go back to")
    parser.add_argument(
        "--as-owner",
        action="store_true",
        help="manage: as the database's owner (remove_business and take_back only)",
    )
    parser.add_argument("--version", help="bundle: the release's version")
    parser.add_argument("--out", type=Path, default=Path("dist"), help="bundle: where to write it")
    argv = list(sys.argv[1:] if argv is None else argv)
    argv, command = _split_managed(argv)
    args, extra = parser.parse_known_args(argv)
    where = where or Settings(root=args.root)
    try:
        if args.action == "bundle":
            target, manifest = make_bundle(HERE.parent, args.version, args.out)
            out(f"Wrote {target} ({len(manifest['files'])} files, version {manifest['version']}).")
            return 0
        if args.action == "status":
            for line in status_lines(where.root):
                out(line)
            return 0
        if args.action == "manage":
            if args.dry_run or extra:
                # Never swallow it: the command would then run for real.
                raise SpecError(
                    "Put the command's own options after its name: host.py manage COMMAND --dry-run"
                )
            if not command:
                raise SpecError("Give the command: host.py manage check_in")
            if current_version(where.root) is None:
                raise SpecError("No release is installed yet.")
            result = run(manage_job(where.root, command, as_owner=args.as_owner), check=False)
            return result.returncode
        if extra:
            parser.error(f"unrecognised arguments: {' '.join(extra)}")
        hidden = []
        if args.action == "setup":
            if len(args.args) != 1 or not args.acme_email:
                raise SpecError("Give the spec (a file, or - for standard input) and --acme-email.")
            name = args.args[0]
            try:
                text = (stdin or sys.stdin).read() if name == "-" else Path(name).read_text()
                spec = json.loads(text)
            except (OSError, ValueError) as exc:
                raise SpecError(f"Can't read the spec: {exc}") from None
            hidden = list((spec.get("secrets") or {}).values()) if isinstance(spec, dict) else []
            plan = setup_plan(
                spec, where, acme_email=args.acme_email, python=args.python or "python3",
                updates_domain=args.updates_domain, packages=not args.no_packages,
            )  # fmt: skip
            after = "Next: python3 host.py release acpos-VERSION.tar.gz"
        elif args.action == "release":
            if len(args.args) != 1:
                raise SpecError("Give the release bundle: host.py release acpos-1.0.0.tar.gz")
            plan, version = release_plan(Path(args.args[0]), where, python=args.python)
            after = f"{version} is in use."
        else:
            plan, version = rollback_plan(where, to=args.to)
            after = f"Back on {version}. Database changes made since were not undone."
    except (SpecError, BundleError, render.RenderError) as exc:
        out(f"Refused: {exc}")
        return 2
    if not args.dry_run and hasattr(os, "geteuid") and os.geteuid() != 0:
        out("Run it as root (sudo): it writes under /srv, /etc and the database.")
        return 2
    runner = runner_class(hidden, out=out)
    ok = provision.execute(plan, dry_run=args.dry_run, runner=runner)
    if ok and not args.dry_run:
        out(after)
    return 0 if ok else 1


if __name__ == "__main__":
    sys.exit(main())
