"""Settings shared by every deployment mode.

Deployment-specific modules (shared, dedicated, local, hybrid) import this and change only
configuration. No customer-specific code paths exist (PRD §3, ADR-013).
"""

import os
from datetime import timedelta
from pathlib import Path

import dj_database_url

BASE_DIR = Path(__file__).resolve().parent.parent.parent  # backend/
REPO_ROOT = BASE_DIR.parent


def _load_env_file(path):
    """Read KEY=VALUE lines from a local, uncommitted `.env` file. Real environment variables
    win. No quoting or interpolation: keep values plain."""
    if not path.is_file():
        return
    for line in path.read_text(encoding="utf-8").splitlines():
        line = line.strip()
        if line and not line.startswith("#") and "=" in line:
            key, value = line.split("=", 1)
            os.environ.setdefault(key.strip(), value.strip())


_load_env_file(BASE_DIR / ".env")


def env(name, default=None):
    return os.environ.get(name, default)


def env_bool(name, default=False):
    value = os.environ.get(name)
    if value is None:
        return default
    return value.strip().lower() in {"1", "true", "yes", "on"}


SECRET_KEY = env("SECRET_KEY")
# Step 5.5: encrypts two-step sign-in secrets. Empty = derived from SECRET_KEY (on a local
# server, the key file kept with the database). Changing it means everyone sets two-step up
# again; nothing else is lost.
MFA_KEY = env("MFA_KEY", "")
# Step 6.1: encrypts each business's payment-provider keys. Empty = derived from SECRET_KEY,
# like MFA_KEY, which only a local or development server may do: a hosted server refuses to
# start without its own PAYMENTS_KEY (ADR-063). Changing it means owners enter their provider
# keys again (doc 21 §5.2).
PAYMENTS_KEY = env("PAYMENTS_KEY", "")
# A dedicated or local server may use its own provider key (one business, one account); the
# owner then does not type it in. It is never used on a shared server (ADR-063).
# Email and SMS through Brevo (doc 30, ADR-065). All from the environment; with no key the
# channels are off. The sender email must be one verified in Brevo; the SMS sender is up to 11
# letters or digits.
BREVO_API_KEY = env("BREVO_API_KEY", "")
BREVO_SENDER_EMAIL = env("BREVO_SENDER_EMAIL", "")
BREVO_SENDER_NAME = env("BREVO_SENDER_NAME", "Alfa Calix POS")
BREVO_SMS_SENDER = env("BREVO_SMS_SENDER", "")
MESSAGING_SMS_DAILY_CAP = int(env("MESSAGING_SMS_DAILY_CAP", "30"))  # per business per day
PAYSTACK_SECRET_KEY = env("PAYSTACK_SECRET_KEY", "")
PAYSTACK_WEBHOOK_SECRET = env("PAYSTACK_WEBHOOK_SECRET", "")
# The fake payment provider (tests and the demo). Never on in production settings.
PAYMENTS_FAKE_PROVIDER = env_bool("PAYMENTS_FAKE_PROVIDER", False)
PAYMENTS_FAKE_APPROVE_SECONDS = int(env("PAYMENTS_FAKE_APPROVE_SECONDS", "5"))
# Live (real-money) provider accounts stay refused until Paystack answers S9 §7 (ADR-052).
PAYMENTS_LIVE_ALLOWED = env_bool("PAYMENTS_LIVE_ALLOWED", False)
DEBUG = env_bool("DEBUG", False)
ALLOWED_HOSTS = [h for h in env("ALLOWED_HOSTS", "").split(",") if h]

# shared | dedicated | local | hybrid  (doc 07 §1)
DEPLOYMENT_MODE = env("DEPLOYMENT_MODE", "shared")
INSTALLATION_ID = env("INSTALLATION_ID", "dev-installation")

INSTALLED_APPS = [
    "django.contrib.contenttypes",
    "django.contrib.auth",
    "corsheaders",
    "rest_framework",
    "drf_spectacular",
    "apps.platform_core",
    "apps.audit",
    "apps.subscriptions",
    "apps.organisations",
    "apps.accounts",
    "apps.access_control",
    "apps.approvals",
    "apps.catalogue",
    "apps.inventory",
    "apps.customers",
    "apps.expenses",
    "apps.purchasing",
    "apps.reporting",
    "apps.cash_management",
    "apps.migration",
    "apps.sales",
    "apps.payments",
    "apps.messaging",
    "apps.pricing",
    "apps.labels",
    "apps.sync",
    "apps.onboarding",
]

MIDDLEWARE = [
    "django.middleware.security.SecurityMiddleware",
    "apps.platform_core.middleware.RequestContextMiddleware",
    "corsheaders.middleware.CorsMiddleware",
    "django.middleware.common.CommonMiddleware",
]

ROOT_URLCONF = "config.urls"
WSGI_APPLICATION = "config.wsgi.application"
ASGI_APPLICATION = "config.asgi.application"


# Development uses SQLite by default (product-owner decision, 30 Nov 2026) and PostgreSQL on
# request (ACPOS_DB=postgres, step 4.0); production uses PostgreSQL. Code stays portable.
# Django's PostgreSQL backend plus row-level security (step 8.2, apps/platform_core/postgres).
POSTGRES_ENGINES = ("django.db.backends.postgresql", "apps.platform_core.postgres")


def configure_database(db):
    """Settings every database connection needs. Returns `db` for chaining."""
    db["ATOMIC_REQUESTS"] = True
    if db["ENGINE"] == "django.db.backends.postgresql":
        db["ENGINE"] = "apps.platform_core.postgres"
    if "sqlite" in db["ENGINE"]:
        options = db.setdefault("OPTIONS", {})
        # SQLite fails a readerâ†’writer lock upgrade at once ("database is locked") when two
        # requests read then write concurrently; the busy timeout does not help there.
        # IMMEDIATE transactions take the write lock up front, so writers queue and wait
        # (up to `timeout` seconds) instead. WAL lets reads continue while a write runs.
        options.setdefault("transaction_mode", "IMMEDIATE")
        options.setdefault("timeout", 20)
        options.setdefault("init_command", "PRAGMA journal_mode=WAL; PRAGMA synchronous=NORMAL;")
    return db


def database_url():
    """DATABASE_URL wins (servers). On a developer machine, ACPOS_DB=postgres picks the local
    PostgreSQL in POSTGRES_URL (step 4.0); anything else is the SQLite file."""
    if env("DATABASE_URL"):
        return env("DATABASE_URL")
    choice = env("ACPOS_DB", "sqlite").strip().lower()
    if choice == "postgres":
        if not env("POSTGRES_URL"):
            raise RuntimeError("ACPOS_DB=postgres needs POSTGRES_URL (in backend/.env)")
        return env("POSTGRES_URL")
    if choice != "sqlite":
        raise RuntimeError(f"ACPOS_DB must be 'sqlite' or 'postgres', not {choice!r}")
    return f"sqlite:///{BASE_DIR / 'db.sqlite3'}"


DATABASES = {"default": configure_database(dj_database_url.parse(database_url(), conn_max_age=60))}

DEFAULT_AUTO_FIELD = "django.db.models.BigAutoField"
AUTH_USER_MODEL = "accounts.User"

PASSWORD_HASHERS = [
    "django.contrib.auth.hashers.Argon2PasswordHasher",
    "django.contrib.auth.hashers.PBKDF2PasswordHasher",
]
AUTH_PASSWORD_VALIDATORS = [
    {
        "NAME": "django.contrib.auth.password_validation.MinimumLengthValidator",
        "OPTIONS": {"min_length": 10},
    },
    {"NAME": "django.contrib.auth.password_validation.CommonPasswordValidator"},
    {"NAME": "django.contrib.auth.password_validation.NumericPasswordValidator"},
]

LANGUAGE_CODE = "en-gb"
TIME_ZONE = "UTC"  # storage in UTC; organisation timezone used for display (doc 05 §1)
USE_I18N = True
USE_TZ = True

REST_FRAMEWORK = {
    "DEFAULT_AUTHENTICATION_CLASSES": ["apps.accounts.authentication.DeviceTokenAuthentication"],
    "DEFAULT_PERMISSION_CLASSES": ["apps.platform_core.policy.HasPolicy"],
    "DEFAULT_RENDERER_CLASSES": ["rest_framework.renderers.JSONRenderer"],
    "DEFAULT_PARSER_CLASSES": ["rest_framework.parsers.JSONParser"],
    "DEFAULT_SCHEMA_CLASS": "drf_spectacular.openapi.AutoSchema",
    "EXCEPTION_HANDLER": "apps.platform_core.errors.problem_exception_handler",
    "DEFAULT_PAGINATION_CLASS": "apps.platform_core.pagination.DefaultCursorPagination",
    "PAGE_SIZE": 50,
    "DEFAULT_THROTTLE_CLASSES": [],
    "DEFAULT_THROTTLE_RATES": {
        "auth": "20/min",
        "payment_webhook": "120/min",
        "payment_account": "10/hour",
    },
    "UNAUTHENTICATED_USER": None,
}

SPECTACULAR_SETTINGS = {
    "TITLE": "Alfa Calix Universal POS API",
    "VERSION": "0.1.0",
    "SERVE_INCLUDE_SCHEMA": False,
    "COMPONENT_SPLIT_REQUEST": True,
    "APPEND_COMPONENTS": {
        "securitySchemes": {
            "deviceToken": {"type": "http", "scheme": "bearer", "bearerFormat": "opaque"}
        }
    },
    "SECURITY": [{"deviceToken": []}],
    "ENUM_NAME_OVERRIDES": {
        "MembershipStatusEnum": "apps.accounts.models.Membership.Status",
        "DeviceStatusEnum": "apps.accounts.models.Device.Status",
        # Sale tenders and the customer ledger share one set of values.
        "TenderVerificationEnum": "apps.sales.models.SaleTender.Verification",
        "ExpenseVerificationEnum": "apps.expenses.models.Expense.Verification",
        "ShiftStatusEnum": "apps.cash_management.models.Shift.Status",  # step 4.1
        "StockTransferStatusEnum": "apps.inventory.models.StockTransfer.Status",  # step 4.6
        "StocktakeStatusEnum": "apps.inventory.models.Stocktake.Status",
        "PurchaseOrderStatusEnum": "apps.purchasing.models.PurchaseOrder.Status",  # step 4.7
        "MethodEnum": "apps.sales.models.SaleTender.Method",  # keeps its name beside the next
        "SupplierPaymentMethodEnum": "apps.purchasing.models.SupplierLedgerEntry.Method",
        "ProviderAccountStatusEnum": "apps.payments.models.ProviderAccount.Status",  # step 6.1
        "PaymentAttemptStatusEnum": "apps.payments.models.PaymentAttempt.Status",
        "FeeScheduleMethodEnum": "apps.pricing.models.PaymentFeeSchedule.Method",  # step 6.6
        "PriceRunStatusEnum": "apps.pricing.models.PriceRecommendationRun.Status",  # step 6.7
        "PriceLineStatusEnum": "apps.pricing.models.PriceRecommendationLine.Status",
    },
}

# Sync (doc 06, doc 11). Event JSON Schemas are read from contracts/sync/.
CONTRACTS_DIR = env("CONTRACTS_DIR", str(REPO_ROOT / "contracts"))

# Licences (ADR-057, step 8.4). The public keys ship with the app; licences apply to local
# servers and dedicated installations once a key is shipped (local.py, production.py).
from apps.subscriptions.licence_keys import PUBLIC_KEYS as _LICENCE_KEYS  # noqa: E402

LICENCE_PUBLIC_KEYS = dict(_LICENCE_KEYS)
LICENCE_MODE = "off"
# Where this installation checks in each day, and its token (from the control centre's
# `installation_token`). Empty: no check-in.
CONTROL_CENTRE_URL = env("CONTROL_CENTRE_URL", "")
CONTROL_CENTRE_TOKEN = env("CONTROL_CENTRE_TOKEN", "")

# The release's version (reported at check-in): a release bundle carries backend/VERSION
# (deploy/host.py, ADR-060); APP_VERSION overrides it; "dev" otherwise.
try:
    _VERSION_FILE = (BASE_DIR / "VERSION").read_text(encoding="utf-8").strip()
except OSError:
    _VERSION_FILE = ""
APP_VERSION = env("APP_VERSION", "") or _VERSION_FILE or "dev"

# Hosted backups (step 8.6, ADR-056). BACKUP_KEY seals this installation's backups (only
# the backup job gets it). BACKUP_STATUS_FILE is the VPS's report of the last backup and
# restore check, read for the check-in. BACKUP_WORK_DIR holds a restore check's open copy.
BACKUP_KEY = env("BACKUP_KEY", "")
BACKUP_STATUS_FILE = env("BACKUP_STATUS_FILE", "")
BACKUP_WORK_DIR = env("BACKUP_WORK_DIR", "") or None
SYNC_MIN_CLIENT_SCHEMA = int(env("SYNC_MIN_CLIENT_SCHEMA", "1"))
SYNC_MAX_BATCH = 200
SYNC_MAX_PULL = 1000

# Device tokens (ADR-035)
ACCESS_TOKEN_TTL = timedelta(minutes=int(env("ACCESS_TOKEN_TTL_MINUTES", "15")))
REFRESH_TOKEN_TTL = timedelta(days=int(env("REFRESH_TOKEN_TTL_DAYS", "30")))

# Origins allowed to call the API: web app, Capacitor and Electron schemes (doc 08 §3).
CORS_ALLOWED_ORIGINS = [o for o in env("CORS_ALLOWED_ORIGINS", "").split(",") if o]

CACHES = {"default": {"BACKEND": "django.core.cache.backends.locmem.LocMemCache"}}

# Row-level security (step 8.2): policies also bind the tables' owner. Only the tests want
# that (they connect as the owner); hosted installations connect as a runtime role that owns
# nothing, which the policies always bind.
RLS_FORCE = False
# Hosted installations (step 8.2): the role the app connects as. Set only in the migrate
# job's settings (migrate.env), so each migrate re-applies that role's grants.
DB_RUNTIME_ROLE = env("DB_RUNTIME_ROLE", "")

LOGGING = {
    "version": 1,
    "disable_existing_loggers": False,
    "filters": {"context": {"()": "apps.platform_core.logging.RequestContextFilter"}},
    "formatters": {"json": {"()": "apps.platform_core.logging.JsonFormatter"}},
    "handlers": {
        "console": {"class": "logging.StreamHandler", "formatter": "json", "filters": ["context"]}
    },
    "root": {"handlers": ["console"], "level": env("LOG_LEVEL", "INFO")},
    "loggers": {"django.db.backends": {"level": "WARNING"}},
}

SECURE_CONTENT_TYPE_NOSNIFF = True
X_FRAME_OPTIONS = "DENY"

from corsheaders.defaults import default_headers  # noqa: E402

CORS_ALLOW_HEADERS = (*default_headers, "idempotency-key", "x-request-id", "if-match")
CORS_EXPOSE_HEADERS = ["x-request-id", "x-left-out"]
CORS_ALLOW_CREDENTIALS = False  # bearer tokens, no cookies (ADR-035)
