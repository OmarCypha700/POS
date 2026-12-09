from .base import *  # noqa: F403
from .base import database_from_url, env

DEBUG = False
SECRET_KEY = "test-only-control-centre-key-not-for-any-server"  # noqa: S105
ALLOWED_HOSTS = ["testserver", "localhost"]

# CC_DB=postgres runs the tests on PostgreSQL (DATABASE_URL); SQLite otherwise.
DATABASES = {
    "default": (
        database_from_url(env("DATABASE_URL"))
        if env("CC_DB") == "postgres"
        else {"ENGINE": "django.db.backends.sqlite3", "NAME": ":memory:"}
    )
}

# Fast hashing in tests only.
PASSWORD_HASHERS = ["django.contrib.auth.hashers.MD5PasswordHasher"]
# Each test gets its own key file (conftest.py).
VAULT_KEY_FILE = ""
LICENCE_KEY_FILE = ""
PUBLIC_URL = "https://cc.example.test"
BACKEND_IMAGE = "registry.example.test/acpos-backend"
