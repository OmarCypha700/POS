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


def env(name, default=None):
    return os.environ.get(name, default)


def env_bool(name, default=False):
    value = os.environ.get(name)
    if value is None:
        return default
    return value.strip().lower() in {"1", "true", "yes", "on"}


SECRET_KEY = env("SECRET_KEY")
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
    "apps.catalogue",
    "apps.inventory",
    "apps.customers",
    "apps.expenses",
    "apps.reporting",
    "apps.migration",
    "apps.sales",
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


# Development uses SQLite by product-owner decision (30 Nov 2026); production uses PostgreSQL.
# Code must stay portable until PostgreSQL is introduced (see ADR-036 note).
def configure_database(db):
    """Settings every database connection needs. Returns `db` for chaining."""
    db["ATOMIC_REQUESTS"] = True
    if "sqlite" in db["ENGINE"]:
        options = db.setdefault("OPTIONS", {})
        # SQLite fails a reader→writer lock upgrade at once ("database is locked") when two
        # requests read then write concurrently; the busy timeout does not help there.
        # IMMEDIATE transactions take the write lock up front, so writers queue and wait
        # (up to `timeout` seconds) instead. WAL lets reads continue while a write runs.
        options.setdefault("transaction_mode", "IMMEDIATE")
        options.setdefault("timeout", 20)
        options.setdefault("init_command", "PRAGMA journal_mode=WAL; PRAGMA synchronous=NORMAL;")
    return db


DATABASES = {
    "default": configure_database(
        dj_database_url.parse(
            env("DATABASE_URL", f"sqlite:///{BASE_DIR / 'db.sqlite3'}"),
            conn_max_age=60,
        )
    )
}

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
    "DEFAULT_THROTTLE_RATES": {"auth": "20/min"},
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
    },
}

# Sync (doc 06, doc 11). Event JSON Schemas are read from contracts/sync/.
CONTRACTS_DIR = env("CONTRACTS_DIR", str(REPO_ROOT / "contracts"))
SYNC_MIN_CLIENT_SCHEMA = int(env("SYNC_MIN_CLIENT_SCHEMA", "1"))
SYNC_MAX_BATCH = 200
SYNC_MAX_PULL = 1000

# Device tokens (ADR-035)
ACCESS_TOKEN_TTL = timedelta(minutes=int(env("ACCESS_TOKEN_TTL_MINUTES", "15")))
REFRESH_TOKEN_TTL = timedelta(days=int(env("REFRESH_TOKEN_TTL_DAYS", "30")))

# Origins allowed to call the API: web app, Capacitor and Electron schemes (doc 08 §3).
CORS_ALLOWED_ORIGINS = [o for o in env("CORS_ALLOWED_ORIGINS", "").split(",") if o]

CACHES = {"default": {"BACKEND": "django.core.cache.backends.locmem.LocMemCache"}}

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
CORS_EXPOSE_HEADERS = ["x-request-id"]
CORS_ALLOW_CREDENTIALS = False  # bearer tokens, no cookies (ADR-035)
