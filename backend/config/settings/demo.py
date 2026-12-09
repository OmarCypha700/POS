"""Demo / test hosting: one process serves the API and the built frontend, on SQLite.

Not a production configuration (production is PostgreSQL behind HTTPS; doc 07). Use it to
let people try the system on one machine or a small server without Docker:

    python demo.py serve        (see docs/10-DEMO-HOSTING.md)
"""

import dj_database_url

from .base import *  # noqa: F403
from .base import BASE_DIR, MIDDLEWARE, REPO_ROOT, configure_database, env, env_bool
from .serving import built_frontend, secret_key

DEPLOYMENT_MODE = "shared"
SIGNUP_OPEN = env_bool("DEMO_SIGNUP_OPEN", True)
DEBUG = env_bool("DEBUG", False)


SECRET_KEY = secret_key(
    env("SECRET_KEY"), env("DEMO_SECRET_FILE", str(BASE_DIR / ".demo_secret_key"))
)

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
# FRONTEND_DIST set but empty: this site serves the API only, and the web app is hosted
# elsewhere (e.g. PythonAnywhere for the API and Vercel for the app; doc 10 §8).
_dist = env("FRONTEND_DIST", str(REPO_ROOT / "frontend" / "out"))
if _dist:
    globals().update(built_frontend(MIDDLEWARE, _dist))

# Step 6.1: the fake payment provider, for trying the payment screens without a provider
# account. Its payments are not real.
PAYMENTS_FAKE_PROVIDER = env_bool("PAYMENTS_FAKE_PROVIDER", True)
