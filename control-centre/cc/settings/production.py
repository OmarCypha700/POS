"""The control centre on its own server, behind Caddy. Everything comes from the environment,
and it refuses to start without what it needs."""

from pathlib import Path

from django.core.exceptions import ImproperlyConfigured

from .base import *  # noqa: F403
from .base import CONTRACTS_DIR, database_from_url, env, env_list


def _required(name):
    value = env(name)
    if not value:
        raise ImproperlyConfigured(f"{name} must be set.")
    return value


DEBUG = False
SECRET_KEY = _required("SECRET_KEY")
if len(SECRET_KEY) < 50 or len(set(SECRET_KEY)) < 5:
    raise ImproperlyConfigured("SECRET_KEY is too weak: use at least 50 random characters.")
ALLOWED_HOSTS = env_list("ALLOWED_HOSTS")
if not ALLOWED_HOSTS:
    raise ImproperlyConfigured("ALLOWED_HOSTS must be set.")
CSRF_TRUSTED_ORIGINS = [f"https://{host}" for host in ALLOWED_HOSTS]

DATABASES = {"default": database_from_url(_required("DATABASE_URL"))}

VAULT_KEY_FILE = _required("VAULT_KEY_FILE")
if not Path(VAULT_KEY_FILE).is_file():
    raise ImproperlyConfigured("VAULT_KEY_FILE does not exist: run `vault_key create` first.")

# Behind Caddy, which sets X-Forwarded-Proto and X-Forwarded-For.
BEHIND_PROXY = True
SECURE_PROXY_SSL_HEADER = ("HTTP_X_FORWARDED_PROTO", "https")
SECURE_SSL_REDIRECT = True
SECURE_REDIRECT_EXEMPT = [r"^healthz$"]
SECURE_HSTS_SECONDS = 365 * 24 * 60 * 60
SECURE_HSTS_INCLUDE_SUBDOMAINS = True
# Joining the browsers' preload list binds the whole platform domain for good: a decision for
# the domain's owner, not a setting (as in the POS, step 8.1).
SILENCED_SYSTEM_CHECKS = ["security.W021"]
SESSION_COOKIE_SECURE = True
CSRF_COOKIE_SECURE = True
SECURE_CONTENT_TYPE_NOSNIFF = True
SECURE_REFERRER_POLICY = "same-origin"

STATIC_ROOT = _required("STATIC_ROOT")
LICENCE_KEY_FILE = _required("LICENCE_KEY_FILE")
if not Path(LICENCE_KEY_FILE).is_file():
    raise ImproperlyConfigured("LICENCE_KEY_FILE does not exist: run `licence_key create` first.")
if not (Path(CONTRACTS_DIR) / "control-centre").is_dir():
    raise ImproperlyConfigured("CONTRACTS_DIR must hold the control-centre schemas.")
PUBLIC_URL = _required("PUBLIC_URL").rstrip("/")
if not PUBLIC_URL.startswith("https://"):
    raise ImproperlyConfigured("PUBLIC_URL must start with https://.")

LOGGING = {
    "version": 1,
    "disable_existing_loggers": False,
    "handlers": {"console": {"class": "logging.StreamHandler"}},
    "root": {"handlers": ["console"], "level": "INFO"},
}
