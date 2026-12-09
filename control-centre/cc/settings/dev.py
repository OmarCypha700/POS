"""Development on this PC: SQLite, a throwaway secret key, a vault key file outside the repo."""

from .base import *  # noqa: F403
from .base import BASE_DIR, database_from_url, env

DEBUG = True
SECRET_KEY = "dev-only-control-centre-key-not-for-any-server"  # noqa: S105
ALLOWED_HOSTS = ["localhost", "127.0.0.1"]

DATABASES = {
    "default": (
        database_from_url(env("DATABASE_URL"))
        if env("DATABASE_URL")
        else {"ENGINE": "django.db.backends.sqlite3", "NAME": BASE_DIR / "cc-dev.sqlite3"}
    )
}

# Kept out of the repository (see .gitignore); `manage.py vault_key create` makes it.
VAULT_KEY_FILE = env("VAULT_KEY_FILE", str(BASE_DIR / ".dev-vault.key"))
LICENCE_KEY_FILE = env("LICENCE_KEY_FILE", str(BASE_DIR / ".dev-licence.key"))
PUBLIC_URL = env("PUBLIC_URL", "http://localhost:8400")
