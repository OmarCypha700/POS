"""Demo / test hosting: one process serves the API and the built frontend, on SQLite.

Not a production configuration (production is PostgreSQL behind HTTPS; doc 07). Use it to
let people try the system on one machine or a small server without Docker:

    python demo.py serve        (see docs/10-DEMO-HOSTING.md)
"""

import secrets
from pathlib import Path

import dj_database_url

from .base import *  # noqa: F403
from .base import BASE_DIR, MIDDLEWARE, REPO_ROOT, configure_database, env, env_bool

DEPLOYMENT_MODE = "shared"
SIGNUP_OPEN = env_bool("DEMO_SIGNUP_OPEN", True)
DEBUG = env_bool("DEBUG", False)


def _secret_key():
    """SECRET_KEY from the environment, else one generated once and kept beside the DB."""
    value = env("SECRET_KEY")
    if value:
        return value
    path = Path(env("DEMO_SECRET_FILE", str(BASE_DIR / ".demo_secret_key")))
    if path.exists():
        return path.read_text().strip()
    value = secrets.token_urlsafe(50)
    path.write_text(value)
    try:
        path.chmod(0o600)
    except OSError:
        pass  # Windows: file permissions follow the folder's ACL
    return value


SECRET_KEY = _secret_key()

# Its own SQLite file, separate from the developer database (override with DATABASE_URL).
# Waitress serves requests on several threads: configure_database() makes SQLite writers
# queue instead of failing with "database is locked".
DATABASES = {
    "default": configure_database(
        dj_database_url.parse(
            env("DATABASE_URL", f"sqlite:///{BASE_DIR / 'demo.sqlite3'}"), conn_max_age=60
        )
    )
}

# Comma-separated host names the demo is reached by, e.g. "demo.example.com".
ALLOWED_HOSTS = [
    h.strip() for h in env("ALLOWED_HOSTS", "localhost,127.0.0.1").split(",") if h.strip()
]

# Same origin for app and API, so no CORS is needed. Add origins only for a separately
# hosted frontend.
CORS_ALLOWED_ORIGINS = [o for o in env("CORS_ALLOWED_ORIGINS", "").split(",") if o]

# Behind a reverse proxy that terminates HTTPS (recommended for any public demo), set
# DEMO_BEHIND_HTTPS_PROXY=1 so Django trusts X-Forwarded-Proto and sends HSTS.
if env_bool("DEMO_BEHIND_HTTPS_PROXY", False):
    SECURE_PROXY_SSL_HEADER = ("HTTP_X_FORWARDED_PROTO", "https")
    SECURE_HSTS_SECONDS = 3600
    SECURE_SSL_REDIRECT = True

# ---- Built frontend (Next.js static export), served by WhiteNoise -------------------
FRONTEND_DIST = Path(env("FRONTEND_DIST", str(REPO_ROOT / "frontend" / "out")))
MIDDLEWARE = [
    MIDDLEWARE[0],  # SecurityMiddleware
    "whitenoise.middleware.WhiteNoiseMiddleware",
    *MIDDLEWARE[1:],
    "django.middleware.clickjacking.XFrameOptionsMiddleware",  # pages must not be framed
]

# The API authenticates with bearer tokens, never cookies, so CSRF middleware does not
# apply (doc 08 §3). HSTS / SSL redirect are enabled by DEMO_BEHIND_HTTPS_PROXY above.
SILENCED_SYSTEM_CHECKS = ["security.W003"]
STATIC_URL = "/_static/"  # Django serves no static files of its own
WHITENOISE_ROOT = str(FRONTEND_DIST)
WHITENOISE_INDEX_FILE = True  # /login/ -> login/index.html
WHITENOISE_AUTOREFRESH = False


def _immutable(path, url):
    # Next.js content-hashes everything under /_next/static/.
    return url.startswith("/_next/static/")


WHITENOISE_IMMUTABLE_FILE_TEST = _immutable


def _no_cache_for_worker(headers, path, url):
    # The service worker and app manifest must be re-checked on every load, so devices pick
    # up new app versions (doc 11 §5, ADR-048). Everything else keeps WhiteNoise's caching.
    if url in ("/sw.js", "/manifest.webmanifest"):
        headers["Cache-Control"] = "no-cache"


WHITENOISE_ADD_HEADERS_FUNCTION = _no_cache_for_worker
WHITENOISE_MIMETYPES = {".webmanifest": "application/manifest+json"}
