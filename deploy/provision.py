"""Set up or remove one dedicated customer on this VPS (step 8.5, doc 24 §5.4, ADR-058).

The control centre never connects in here. Staff run its `provisioning_spec` (or `removal
spec`) command on the control centre's server and pipe the JSON straight to this script over
ssh, so the secrets go from the vault to this VPS and nowhere else:

    manage.py provisioning_spec SLUG --staff YOU | ssh VPS sudo python3 \\
        /srv/acpos/deploy/provision.py apply --dry-run -

    python3 provision.py apply  [--dry-run] [--root /srv/acpos] SPEC|-
    python3 provision.py remove [--dry-run] [--root /srv/acpos] --confirm SLUG SPEC|-

--dry-run checks the spec and prints every step, file and command, then stops: nothing is
written or run, and no secret is printed. `apply` is safe to run again: it rewrites the same
files, keeps the database and its data, and changes no secret. `remove` deletes the
customer's database and files for good; backups are separate (step 8.6).

Standard library only (Python 3.11+, as on the VPS), plus render.py beside it.
"""

import argparse
import json
import os
import re
import shlex
import subprocess
import sys
import time
import urllib.error
import urllib.request
import uuid
from dataclasses import dataclass
from pathlib import Path

HERE = Path(__file__).resolve().parent
sys.path.insert(0, str(HERE))
import render  # noqa: E402

DEFAULT_ROOT = Path("/srv/acpos")
CRON_DIR = Path("/etc/cron.d")
POSTGRES = "acpos-platform-postgres-1"  # container names from platform/compose.yml
CADDY = "acpos-platform-caddy-1"
ADMIN_ROLE = "acpos_admin"
READY_TRIES, READY_PAUSE = 30, 10  # five minutes for the certificate and the first start


class SpecError(ValueError):
    pass


class StepFailed(RuntimeError):
    pass


# ---- What a plan is made of -----------------------------------------------------------


@dataclass
class Write:
    path: Path
    text: str
    mode: int = 0o644
    secret: bool = False

    def describe(self):
        hidden = ", values hidden" if self.secret else ""
        return (
            f"write {self.path} (mode {self.mode:o}, {len(self.text.splitlines())} lines{hidden})"
        )


@dataclass
class Delete:
    path: Path

    def describe(self):
        return f"delete {self.path}"


@dataclass
class Run:
    argv: list
    input: str | None = None  # never printed: it may hold passwords
    tolerate: str = ""  # an error message that means "already done"

    def describe(self):
        text = shlex.join(str(a) for a in self.argv)
        return text + ("  < (input hidden)" if self.input is not None else "")


@dataclass
class WaitReady:
    url: str

    def describe(self):
        return f"wait until {self.url} answers 200 (up to {READY_TRIES * READY_PAUSE // 60} min)"


@dataclass
class Step:
    title: str
    actions: list


# ---- The spec -------------------------------------------------------------------------


def _need(cond, message):
    if not cond:
        raise SpecError(message)


def check_provision_spec(spec):
    """The same rules as contracts/control-centre/provisioning.v1.schema.json, by hand."""
    _need(isinstance(spec, dict), "The spec is not a JSON object.")
    _need(spec.get("format") == 1, "Unknown spec format (expected 1).")
    _need(spec.get("kind") == "provision", "This is not a provisioning spec.")
    inst = spec.get("installation") or {}
    _need(inst.get("deployment") == "dedicated", "Only dedicated installations are provisioned.")
    try:
        uuid.UUID(str(inst.get("id")))
    except ValueError:
        raise SpecError("installation.id is not a UUID.") from None
    try:
        render.customer_values(
            slug=inst.get("slug"),
            domain=inst.get("domain"),
            backend_image=spec.get("backend_image"),
            frontend_version=inst.get("version"),
        )
    except render.RenderError as exc:
        raise SpecError(str(exc)) from None
    _need(isinstance(inst.get("plan"), str) and inst["plan"], "installation.plan is missing.")
    owner = spec.get("owner") or {}
    _need(owner.get("business") and owner.get("name"), "The owner's business or name is missing.")
    _need(owner.get("email") or owner.get("phone"), "The owner needs an email or phone.")
    secrets = spec.get("secrets") or {}
    for name in ("secret_key", "mfa_key", "payments_key", "db_migrate_password", "backup_key"):
        _need(re.match(r"^[A-Za-z0-9_-]{43,}$", secrets.get(name, "")), f"{name} is too weak.")
    _need(
        re.match(r"^[A-Za-z0-9_-]{43,}$", secrets.get("db_runtime_password", "")),
        "db_runtime_password is too weak.",
    )
    _need(len(secrets.get("owner_first_password", "")) >= 12, "owner_first_password is too short.")
    licence = spec.get("licence")
    _need(
        licence is None or (isinstance(licence, dict) and {"kid", "body", "sig"} <= set(licence)),
        "licence is not a licence document.",
    )
    return spec


def check_remove_spec(spec, confirm):
    _need(isinstance(spec, dict), "The spec is not a JSON object.")
    _need(spec.get("format") == 1, "Unknown spec format (expected 1).")
    _need(spec.get("kind") == "remove", "This is not a removal spec.")
    inst = spec.get("installation") or {}
    _need(render.SLUG.match(str(inst.get("slug", ""))), "installation.slug is not valid.")
    _need(
        confirm == inst["slug"],
        f"Type --confirm {inst['slug']} to remove it: its database is deleted for good.",
    )
    return spec


def names(slug):
    """Database objects for one customer. PostgreSQL names can't hold '-'."""
    under = slug.replace("-", "_")
    return {
        "database": f"acpos_{under}",
        "migrate_role": f"{under}_migrate",
        "runtime_role": f"{under}_app",
        "network": f"acpos_{slug}",
    }


def _literal(value):
    return "'" + value.replace("'", "''") + "'"


def create_database_sql(slug, secrets):
    """Idempotent: makes what is missing, and sets the passwords (the same ones on a re-run).
    Only this customer's two roles may connect to its database (REVOKE ... FROM PUBLIC)."""
    n = names(slug)
    db, mig, app = (f'"{n[k]}"' for k in ("database", "migrate_role", "runtime_role"))
    return "\n".join(
        [
            "DO $$ BEGIN",
            f"  IF NOT EXISTS (SELECT FROM pg_roles WHERE rolname = '{n['migrate_role']}') THEN",
            f"    CREATE ROLE {mig} LOGIN; END IF;",
            f"  IF NOT EXISTS (SELECT FROM pg_roles WHERE rolname = '{n['runtime_role']}') THEN",
            f"    CREATE ROLE {app} LOGIN; END IF;",
            "END $$;",
            f"ALTER ROLE {mig} WITH LOGIN NOSUPERUSER NOCREATEDB NOCREATEROLE NOINHERIT "
            f"PASSWORD {_literal(secrets['db_migrate_password'])};",
            f"ALTER ROLE {app} WITH LOGIN NOSUPERUSER NOCREATEDB NOCREATEROLE NOINHERIT "
            f"PASSWORD {_literal(secrets['db_runtime_password'])};",
            # Names come from the checked slug ([a-z0-9-] only); values go through _literal.
            f"SELECT 'CREATE DATABASE {db} OWNER {mig}' "  # noqa: S608
            f"WHERE NOT EXISTS (SELECT FROM pg_database WHERE datname = '{n['database']}')\\gexec",
            f"REVOKE ALL ON DATABASE {db} FROM PUBLIC;",
            f"GRANT CONNECT, TEMPORARY ON DATABASE {db} TO {mig};",
            f"GRANT CONNECT ON DATABASE {db} TO {app};",
            f"\\connect {db}",
            "REVOKE ALL ON SCHEMA public FROM PUBLIC;",
            f"ALTER SCHEMA public OWNER TO {mig};",
            "",
        ]
    )


def drop_database_sql(slug):
    n = names(slug)
    return "\n".join(
        [
            f'DROP DATABASE IF EXISTS "{n["database"]}" WITH (FORCE);',
            f'DROP ROLE IF EXISTS "{n["runtime_role"]}";',
            f'DROP ROLE IF EXISTS "{n["migrate_role"]}";',
            "",
        ]
    )


def _db_url(role, password, database):
    return f"postgres://{role}:{password}@postgres:5432/{database}"


def _psql(sql):
    return Run(
        ["docker", "exec", "-i", POSTGRES, "psql", "-U", ADMIN_ROLE, "-d", "postgres",
         "-v", "ON_ERROR_STOP=1", "-q"],
        input=sql,
    )  # fmt: skip


def _compose(folder, *args, input=None, tolerate=""):
    compose = ["docker", "compose", "-f", str(folder / "compose.yml")]
    return Run([*compose, *args], input=input, tolerate=tolerate)


# ---- Plans ----------------------------------------------------------------------------


def apply_plan(spec, root=DEFAULT_ROOT, cron_dir=CRON_DIR):
    check_provision_spec(spec)
    inst, secrets, owner = spec["installation"], spec["secrets"], spec["owner"]
    slug, n = inst["slug"], names(inst["slug"])
    folder = root / "customers" / slug
    files = render.customer_files(
        slug=slug,
        domain=inst["domain"],
        backend_image=spec["backend_image"],
        frontend_version=inst["version"],
    )
    runtime_env = render.customer_env(
        slug=slug,
        domain=inst["domain"],
        deployment_mode="dedicated",
        installation_id=inst["id"],
        secrets=secrets,
        database_url=_db_url(n["runtime_role"], secrets["db_runtime_password"], n["database"]),
        control_centre_url=spec["control_centre_url"],
        check_in_token=secrets["check_in_token"],
    )
    migrate_env = render.customer_migrate_env(
        slug=slug,
        database_url=_db_url(n["migrate_role"], secrets["db_migrate_password"], n["database"]),
        runtime_role=n["runtime_role"],
    )
    backup_env = render.customer_backup_env(slug=slug, backup_key=secrets["backup_key"])
    backups = root / "backups" / slug
    backup_py = ["python3", str(HERE / "backup.py")]
    business = {
        "business": owner["business"],
        "owner": owner["name"],
        "email": owner.get("email") or "",
        "phone": owner.get("phone") or "",
        "plan": inst["plan"],
        "password": secrets["owner_first_password"],
        "licence": spec.get("licence"),
    }
    cron = (
        f"# {slug}: daily check-in with the control centre (step 8.5). Made by provisioning.\n"
        f"{17 + len(slug) % 40} 10 * * * root docker compose -f {folder}/compose.yml "
        f"exec -T backend python manage.py check_in 2>&1 | logger -t acpos-{slug}\n"
        "# Nightly backup, sealed and copied off the server (step 8.6).\n"
        f"{10 + len(slug) % 45} 2 * * * root {' '.join(backup_py)} run {slug} --root {root} "
        f"2>&1 | logger -t acpos-{slug}-backup\n"
    )
    drills = (
        "# The month's restore checks of backups, for every customer on this VPS (step 8.6).\n"
        f"40 3 1 * * root {' '.join(backup_py)} drill-due --root {root} "
        "2>&1 | logger -t acpos-backup-drills\n"
    )
    net = n["network"]
    return [
        Step(
            "Write the customer's files",
            [
                Write(root / files_key, text)
                for files_key, text in files.items()
                if files_key.startswith("customers/")
            ]
            + [
                Write(folder / "runtime.env", runtime_env, 0o600, secret=True),
                Write(folder / "migrate.env", migrate_env, 0o600, secret=True),
                Write(folder / "backup.env", backup_env, 0o600, secret=True),
                # The backup job runs as the container's user (10001): only it and root can
                # read the sealed files. The backend reads the status folder.
                Run(
                    [
                        "install",
                        "-d",
                        "-o",
                        "10001",
                        "-g",
                        "10001",
                        "-m",
                        "700",
                        str(backups / "files"),
                    ]
                ),
                Run(["install", "-d", "-m", "755", str(backups / "status")]),
            ],
        ),
        Step(
            "Make the customer's network and join Caddy and PostgreSQL to it",
            [
                Run(["docker", "network", "create", net], tolerate="already exists"),
                Run(
                    ["docker", "network", "connect", "--alias", "postgres", net, POSTGRES],
                    tolerate="already exists",
                ),
                Run(["docker", "network", "connect", net, CADDY], tolerate="already exists"),
            ],
        ),
        Step(
            "Create the database and its two roles (migration, runtime)",
            [_psql(create_database_sql(slug, secrets))],
        ),
        Step("Pull the backend image", [_compose(folder, "pull", "backend")]),
        Step(
            "Migrate, then grant the runtime role",
            [_compose(folder, "run", "--rm", "-T", "migrate")],
        ),
        Step(
            "Create the business and its owner (skipped if it exists)",
            [
                _compose(
                    folder,
                    "run",
                    "--rm",
                    "-T",
                    "--no-deps",
                    "backend",
                    "python",
                    "manage.py",
                    "setup_dedicated",
                    "-",
                    input=json.dumps(business),
                )
            ],
        ),  # fmt: skip
        Step("Start the backend", [_compose(folder, "up", "-d", "--wait", "backend")]),
        Step(
            "Add the site to Caddy",
            [
                Write(root / f"proxy/sites/{slug}.caddy", files[f"proxy/sites/{slug}.caddy"]),
                Run(
                    ["docker", "exec", CADDY, "caddy", "reload", "--config", "/etc/caddy/Caddyfile"]
                ),
            ],
        ),
        Step("Check it answers over HTTPS", [WaitReady(f"https://{inst['domain']}/readyz")]),
        Step(
            "Take the first backup, copy it off the server and restore-check it",
            [
                Run([*backup_py, "run", slug, "--root", str(root)]),
                Run([*backup_py, "drill", slug, "--root", str(root)]),
                Write(cron_dir / "acpos-backup-drills", drills),
            ],
        ),
        Step(
            "Check in with the control centre, then daily",
            [
                _compose(folder, "exec", "-T", "backend", "python", "manage.py", "check_in"),
                Write(cron_dir / f"acpos-{slug}", cron),
            ],
        ),
    ]


def remove_plan(spec, confirm, root=DEFAULT_ROOT, cron_dir=CRON_DIR):
    check_remove_spec(spec, confirm)
    slug = spec["installation"]["slug"]
    folder, net = root / "customers" / slug, names(slug)["network"]
    return [
        Step("Stop the daily check-in", [Delete(cron_dir / f"acpos-{slug}")]),
        Step(
            "Take the site off Caddy",
            [
                Delete(root / f"proxy/sites/{slug}.caddy"),
                Run(
                    ["docker", "exec", CADDY, "caddy", "reload", "--config", "/etc/caddy/Caddyfile"]
                ),
            ],
        ),
        Step(
            "Stop and remove the backend",
            [_compose(folder, "down", "--remove-orphans", tolerate="no such file")],
        ),
        Step("Delete the database and its roles", [_psql(drop_database_sql(slug))]),
        Step(
            "Remove the customer's network",
            [
                Run(["docker", "network", "disconnect", net, CADDY], tolerate="is not connected"),
                Run(
                    ["docker", "network", "disconnect", net, POSTGRES], tolerate="is not connected"
                ),
                Run(["docker", "network", "rm", net], tolerate="not found"),
            ],
        ),
        Step(
            "Delete its backups, here and off the server",
            [
                Run(
                    [
                        "python3",
                        str(HERE / "backup.py"),
                        "purge",
                        slug,
                        "--confirm",
                        slug,
                        "--root",
                        str(root),
                    ]
                )
            ],
        ),  # fmt: skip
        Step("Delete the customer's files", [Delete(folder)]),
    ]


# ---- Running a plan -------------------------------------------------------------------


class Runner:
    """Does the actions. Tests swap `run_command` and `fetch` for fakes."""

    def __init__(self, hidden=(), out=print):
        self.hidden = [h for h in hidden if h]
        self.out = out

    def redact(self, text):
        for value in self.hidden:
            text = text.replace(value, "[hidden]")
        return text

    def run_command(self, action):
        return subprocess.run(  # noqa: S603 - fixed argument lists, no shell
            action.argv, input=action.input, capture_output=True, text=True, check=False
        )

    def fetch(self, url):
        with urllib.request.urlopen(url, timeout=10) as resp:  # noqa: S310 - https only
            return resp.status

    def write(self, action):
        action.path.parent.mkdir(parents=True, exist_ok=True)
        temp = action.path.with_name(action.path.name + ".new")
        fd = os.open(temp, os.O_WRONLY | os.O_CREAT | os.O_TRUNC, action.mode)
        with os.fdopen(fd, "w", encoding="utf-8", newline="\n") as f:
            f.write(action.text)
        os.chmod(temp, action.mode)
        os.replace(temp, action.path)

    def delete(self, action):
        path = action.path
        if path.is_dir():
            for child in sorted(path.rglob("*"), key=lambda p: len(p.parts), reverse=True):
                child.rmdir() if child.is_dir() else child.unlink()
            path.rmdir()
        elif path.exists():
            path.unlink()

    def wait_ready(self, action):
        for _ in range(READY_TRIES):
            try:
                if self.fetch(action.url) == 200:
                    return
            except (urllib.error.URLError, OSError):
                pass
            time.sleep(READY_PAUSE)
        raise StepFailed(f"{action.url} did not answer.")

    def do(self, action):
        if isinstance(action, Write):
            self.write(action)
        elif isinstance(action, Delete):
            self.delete(action)
        elif isinstance(action, WaitReady):
            self.wait_ready(action)
        else:
            result = self.run_command(action)
            output = (result.stderr or "") + (result.stdout or "")
            if result.returncode != 0 and not (action.tolerate and action.tolerate in output):
                raise StepFailed(self.redact(output.strip()) or f"exit {result.returncode}")


def execute(plan, *, dry_run, runner):
    """Each step in order; stops at the first failure. Returns True if all went through."""
    total = len(plan)
    for number, step in enumerate(plan, 1):
        runner.out(f"[{number}/{total}] {step.title}")
        for action in step.actions:
            runner.out(f"    {action.describe()}")
            if dry_run:
                continue
            try:
                runner.do(action)
            except (StepFailed, OSError) as exc:
                runner.out(f"FAILED: {runner.redact(str(exc))}")
                runner.out("Fix the cause and run it again: every step is safe to repeat.")
                return False
    runner.out("Dry run: nothing was written or run." if dry_run else "Done.")
    return True


def main(argv=None, *, runner_class=Runner, stdin=None):
    parser = argparse.ArgumentParser(description=__doc__.split("\n\n")[0])
    parser.add_argument("action", choices=["apply", "remove"])
    parser.add_argument("spec", help="The spec file, or - for standard input")
    parser.add_argument("--dry-run", action="store_true")
    parser.add_argument("--root", type=Path, default=DEFAULT_ROOT)
    parser.add_argument("--cron-dir", type=Path, default=CRON_DIR)
    parser.add_argument("--confirm", help="remove only: the slug, typed again")
    args = parser.parse_args(argv)
    try:
        text = (stdin or sys.stdin).read() if args.spec == "-" else Path(args.spec).read_text()
        spec = json.loads(text)
    except (OSError, ValueError) as exc:
        print(f"Can't read the spec: {exc}", file=sys.stderr)
        return 2
    try:
        if args.action == "apply":
            plan = apply_plan(spec, args.root, args.cron_dir)
        else:
            plan = remove_plan(spec, args.confirm, args.root, args.cron_dir)
    except (SpecError, render.RenderError) as exc:
        print(f"Refused: {exc}", file=sys.stderr)
        return 2
    if not args.dry_run and hasattr(os, "geteuid") and os.geteuid() != 0:
        print("Run it as root (sudo): it writes under /srv and /etc/cron.d.", file=sys.stderr)
        return 2
    hidden = list((spec.get("secrets") or {}).values())
    return 0 if execute(plan, dry_run=args.dry_run, runner=runner_class(hidden)) else 1


if __name__ == "__main__":
    sys.exit(main())
