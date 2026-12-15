"""Hosted installations (step 8.1, ADR-055): a dedicated Business POS customer or the shared
cloud, running in the Linux image behind the VPS's Caddy proxy.

Everything comes from environment variables (the stack's .env, written by provisioning).
Nothing is generated or read from files next to the code, and a missing or weak setting
stops the server at start-up instead of running insecurely.

    DEPLOYMENT_MODE      dedicated | shared
    SECRET_KEY           at least 50 characters, unique per installation
    DATABASE_URL         postgres://<runtime role>@<host>/<database>
    ALLOWED_HOSTS        the customer's domain(s), comma-separated
    INSTALLATION_ID      the control centre's id for this installation
    CORS_ALLOWED_ORIGINS only for app origins other than the site itself (Electron, Capacitor)
"""

from django.core.exceptions import ImproperlyConfigured

from .base import *  # noqa: F403
from .base import DATABASES, MIDDLEWARE, POSTGRES_ENGINES, env, env_bool


def _required(name):
    value = env(name, "").strip()
    if not value:
        raise ImproperlyConfigured(f"{name} must be set for a hosted installation")
    return value


DEPLOYMENT_MODE = _required("DEPLOYMENT_MODE")
if DEPLOYMENT_MODE not in ("dedicated", "shared"):
    raise ImproperlyConfigured("DEPLOYMENT_MODE must be 'dedicated' or 'shared' when hosted")

# Shared cloud: open sign-up. Dedicated: the business is made by provisioning (step 8.5),
# never from the sign-up screen, or anyone reaching a fresh site first could claim it.
SIGNUP_OPEN = DEPLOYMENT_MODE == "shared"
SIGNUP_FIRST_BUSINESS = False
# Dedicated installations run on their licence once the app ships the control centre's key
# (ADR-057); the shared cloud reads plans from its own database.
LICENCE_MODE = (
    "required" if DEPLOYMENT_MODE == "dedicated" and LICENCE_PUBLIC_KEYS else "off"  # noqa: F405
)

SECRET_KEY = _required("SECRET_KEY")
if len(SECRET_KEY) < 50 or len(set(SECRET_KEY)) < 5:
    raise ImproperlyConfigured("SECRET_KEY is too short or too simple for a hosted installation")
INSTALLATION_ID = _required("INSTALLATION_ID")
# The key that encrypts each business's payment-provider keys: its own, never derived from
# SECRET_KEY, so a leak of one does not open the other (ADR-063).
PAYMENTS_KEY = _required("PAYMENTS_KEY")
if len(PAYMENTS_KEY) < 32 or PAYMENTS_KEY in (SECRET_KEY, env("MFA_KEY", "")):
    raise ImproperlyConfigured(
        "PAYMENTS_KEY must be at least 32 characters and differ from SECRET_KEY and MFA_KEY"
    )

DEBUG = False
ALLOWED_HOSTS = [h.strip() for h in _required("ALLOWED_HOSTS").split(",") if h.strip()]

if DATABASES["default"]["ENGINE"] not in POSTGRES_ENGINES:
    raise ImproperlyConfigured("A hosted installation needs PostgreSQL in DATABASE_URL")
if not env("DATABASE_URL"):
    raise ImproperlyConfigured("DATABASE_URL must be set for a hosted installation")
# The restore check (step 8.6) runs in the backup job with ACPOS_RESTORE_CHECK=1: the same
# role, on the scratch database beside the live one (<database>_drill, made and dropped by
# deploy/backup.py). Nothing else ever connects there.
if env_bool("ACPOS_RESTORE_CHECK", False):
    DATABASES["default"]["NAME"] = f"{DATABASES['default']['NAME']}_drill"

# Never the pretend payment provider. Live payments stay refused unless explicitly allowed.
PAYMENTS_FAKE_PROVIDER = False
PAYMENTS_LIVE_ALLOWED = env_bool("PAYMENTS_LIVE_ALLOWED", False)

# ---- HTTPS: Caddy terminates TLS and is the only thing that can reach the app -----------
SECURE_PROXY_SSL_HEADER = ("HTTP_X_FORWARDED_PROTO", "https")
SECURE_SSL_REDIRECT = True
# The container's own health check and Caddy's upstream check call these over plain HTTP
# inside the private network.
SECURE_REDIRECT_EXEMPT = [r"^healthz$", r"^readyz$"]
SECURE_HSTS_SECONDS = int(env("SECURE_HSTS_SECONDS", str(60 * 60 * 24 * 365)))
SECURE_HSTS_INCLUDE_SUBDOMAINS = True
SECURE_REFERRER_POLICY = "same-origin"
SECURE_CROSS_ORIGIN_OPENER_POLICY = "same-origin"
USE_X_FORWARDED_HOST = False
# Never framed (X_FRAME_OPTIONS = "DENY" in base). Caddy serves the app's own pages with the
# same header.
MIDDLEWARE = [*MIDDLEWARE, "django.middleware.clickjacking.XFrameOptionsMiddleware"]

SILENCED_SYSTEM_CHECKS = [
    # The API authenticates with bearer tokens, never cookies, so CSRF middleware does not
    # apply (doc 08 §3, ADR-035).
    "security.W003",
    # HSTS preloading is a separate, hard-to-undo submission per domain; not done by default.
    "security.W021",
]

# Throttles and short-lived caches must be shared by gunicorn's workers in one container.
CACHES = {
    "default": {
        "BACKEND": "django.core.cache.backends.filebased.FileBasedCache",
        "LOCATION": env("CACHE_DIR", "/tmp/acpos-cache"),  # noqa: S108  the container's own tmpfs
    }
}

# Logs stay JSON on standard output; Docker keeps and rotates them (compose template).
