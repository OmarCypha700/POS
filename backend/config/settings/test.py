"""Test settings. Fast hasher; in-memory SQLite until PostgreSQL is introduced."""

from .shared import *  # noqa: F403

SECRET_KEY = "test-only-key"  # noqa: S105
DEBUG = False
ALLOWED_HOSTS = ["testserver"]
PASSWORD_HASHERS = ["django.contrib.auth.hashers.MD5PasswordHasher"]  # speed only; tests
REST_FRAMEWORK = {**REST_FRAMEWORK, "DEFAULT_THROTTLE_RATES": {"auth": "1000/min"}}  # noqa: F405
LOGGING = {"version": 1, "disable_existing_loggers": False}

# A second, empty database standing in for another installation, for migration package
# import tests (step 3.7). Only tests that ask for it use it.
DATABASES = {  # noqa: F405
    **DATABASES,  # noqa: F405
    "import_target": {**DATABASES["default"], "ATOMIC_REQUESTS": False},  # noqa: F405
}
