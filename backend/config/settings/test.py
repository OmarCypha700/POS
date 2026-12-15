"""Test settings. Fast hasher. In-memory SQLite by default; PostgreSQL with ACPOS_DB=postgres
(step 4.0), in throwaway `test_…` databases that the tests create and drop."""

from .shared import *  # noqa: F403

SECRET_KEY = "test-only-key"  # noqa: S105
DEBUG = False
ALLOWED_HOSTS = ["testserver"]
PASSWORD_HASHERS = ["django.contrib.auth.hashers.MD5PasswordHasher"]  # speed only; tests
REST_FRAMEWORK = {  # noqa: F405
    **REST_FRAMEWORK,  # noqa: F405
    "DEFAULT_THROTTLE_RATES": {
        "auth": "1000/min",
        "payment_webhook": "1000/min",
        "payment_account": "1000/hour",
    },
}
PAYMENTS_FAKE_PROVIDER = True  # step 6.1
PAYMENTS_FAKE_APPROVE_SECONDS = 0
LOGGING = {"version": 1, "disable_existing_loggers": False}

# A second, empty database standing in for another installation, for migration package
# import tests (step 3.7). Only tests that ask for it use it.
DATABASES = {  # noqa: F405
    **DATABASES,  # noqa: F405
    "import_target": {  # noqa: F405
        **DATABASES["default"],  # noqa: F405
        "ATOMIC_REQUESTS": False,
        # On PostgreSQL it needs its own test database, or Django treats it as the same one.
        "TEST": {"NAME": f"test_{DATABASES['default']['NAME']}_import_target"},  # noqa: F405
    },
}
if DATABASES["default"]["ENGINE"].endswith("sqlite3"):  # noqa: F405
    DATABASES["import_target"].pop("TEST")  # in-memory SQLite: already separate per alias

# Row-level security binds the test role too, so every PostgreSQL test runs under the
# policies a hosted runtime role meets (step 8.2).
RLS_FORCE = True
