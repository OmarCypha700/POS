"""Developer machine: shared-cloud behaviour, SQLite, debug on."""

from .shared import *  # noqa: F403

DEBUG = True
SECRET_KEY = "dev-only-insecure-key-not-for-production"  # noqa: S105
ALLOWED_HOSTS = ["localhost", "127.0.0.1"]
CORS_ALLOWED_ORIGINS = ["http://localhost:3000", "http://127.0.0.1:3000"]

# Step 6.1: the fake payment provider, for trying the payment screens without a provider
# account. Its payments are not real.
PAYMENTS_FAKE_PROVIDER = env_bool("PAYMENTS_FAKE_PROVIDER", True)  # noqa: F405
