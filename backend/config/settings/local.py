"""Local multi-till server: one business on the shop's own network (doc 07 §6, spike S7,
step 4B.1). One process serves the API and the built app; PostgreSQL only.

    python localserver.py setup | serve | backup | restore | status   (docs/17-LOCAL-SERVER.md)
"""

import json
from pathlib import Path

from django.core.exceptions import ImproperlyConfigured

from .base import *  # noqa: F403
from .base import BASE_DIR, DATABASES, MIDDLEWARE, POSTGRES_ENGINES, REPO_ROOT, env, env_bool
from .serving import built_frontend, secret_key


def _read_tls_info(path):
    try:
        return json.loads(Path(path).read_text(encoding="utf-8"))
    except (OSError, ValueError):
        return {}


DEPLOYMENT_MODE = "local"
# The plan comes from the licence once the app ships the control centre's key (ADR-057);
# until then, from the installer (D-B3) as before.
LICENCE_MODE = "required" if LICENCE_PUBLIC_KEYS else "off"  # noqa: F405 - from base
SIGNUP_OPEN = False
# The business is created by `localserver.py setup`, never from the sign-up screen: anyone
# on the shop's network could otherwise reach a fresh server first.
SIGNUP_FIRST_BUSINESS = False

if DATABASES["default"]["ENGINE"] not in POSTGRES_ENGINES:
    raise ImproperlyConfigured(
        "A local server needs PostgreSQL: set DATABASE_URL=postgres://user:password@host/db"
    )

SECRET_KEY = secret_key(
    env("SECRET_KEY"), env("LOCAL_SECRET_FILE", str(BASE_DIR / ".local_secret_key"))
)
DEBUG = False

# The addresses tills open the server by: its LAN address and name (e.g. 192.168.1.10,
# pos.local). Comma-separated.
ALLOWED_HOSTS = [
    h.strip() for h in env("ALLOWED_HOSTS", "localhost,127.0.0.1").split(",") if h.strip()
]

# HTTPS for the tills (step 4B.2): `localserver.py certificates` writes the shop's
# certificates and the addresses tills use into LOCAL_TLS_DIR. Those addresses are allowed
# here, and the app trusts the HTTPS front (Caddy, on this PC) to say a request was HTTPS.
LOCAL_TLS_DIR = Path(env("LOCAL_TLS_DIR", str(BASE_DIR / ".local_tls")))
_tls = _read_tls_info(LOCAL_TLS_DIR / "info.json")
ALLOWED_HOSTS += [
    h for h in [*_tls.get("names", []), *_tls.get("ips", [])] if h not in ALLOWED_HOSTS
]
if env_bool("LOCAL_BEHIND_HTTPS", bool(_tls)):
    SECURE_PROXY_SSL_HEADER = ("HTTP_X_FORWARDED_PROTO", "https")
    SECURE_HSTS_SECONDS = 3600

# Backups (doc 07 §7): nightly pg_dump, newest 14 kept. Put the folder on a second disk or
# a USB drive, not the disk the database is on.
BACKUP_DIR = env("BACKUP_DIR", str(REPO_ROOT.parent / "POS-backups"))
BACKUP_KEEP = int(env("BACKUP_KEEP", "14"))
PG_BIN = env("PG_BIN", "")  # folder with pg_dump / pg_restore; found automatically if empty

# Running as Windows tasks (step 4B.3, `localserver.py install`): the server's and the HTTPS
# front's logs (rotated, so they never fill the disk), and where Caddy is.
LOCAL_LOG_DIR = Path(env("LOCAL_LOG_DIR", str(BASE_DIR / "logs")))
CADDY_EXE = Path(env("CADDY_EXE", str(REPO_ROOT / "tools" / "caddy" / "caddy.exe")))

globals().update(
    built_frontend(MIDDLEWARE, env("FRONTEND_DIST", str(REPO_ROOT / "frontend" / "out")))
)
