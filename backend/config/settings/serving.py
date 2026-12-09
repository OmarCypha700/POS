"""Settings shared by installations where one process serves the API and the built
frontend: demo hosting (doc 10) and the local multi-till server (step 4B.1, spike S7)."""

import secrets
from pathlib import Path


def secret_key(value, path):
    """SECRET_KEY from the environment, else one generated once and kept in `path`."""
    if value:
        return value
    path = Path(path)
    if path.exists():
        return path.read_text().strip()
    value = secrets.token_urlsafe(50)
    path.write_text(value)
    try:
        path.chmod(0o600)
    except OSError:
        pass  # Windows: file permissions follow the folder's ACL
    return value


def _immutable(path, url):
    # Next.js content-hashes everything under /_next/static/.
    return url.startswith("/_next/static/")


def _no_cache_for_worker(headers, path, url):
    # The service worker and app manifest must be re-checked on every load, so devices pick
    # up new app versions (doc 11 §5, ADR-048). Everything else keeps WhiteNoise's caching.
    if url in ("/sw.js", "/manifest.webmanifest"):
        headers["Cache-Control"] = "no-cache"


def built_frontend(middleware, dist):
    """The Next.js static export, served by WhiteNoise from the same origin as the API."""
    return {
        "FRONTEND_DIST": Path(dist),
        "MIDDLEWARE": [
            middleware[0],  # SecurityMiddleware
            "whitenoise.middleware.WhiteNoiseMiddleware",
            *middleware[1:],
            "django.middleware.clickjacking.XFrameOptionsMiddleware",  # never framed
        ],
        # The API authenticates with bearer tokens, never cookies, so CSRF middleware does
        # not apply (doc 08 §3).
        "SILENCED_SYSTEM_CHECKS": ["security.W003"],
        "STATIC_URL": "/_static/",  # Django serves no static files of its own
        "WHITENOISE_ROOT": str(dist),
        "WHITENOISE_INDEX_FILE": True,  # /login/ -> login/index.html
        "WHITENOISE_AUTOREFRESH": False,
        "WHITENOISE_IMMUTABLE_FILE_TEST": _immutable,
        "WHITENOISE_ADD_HEADERS_FUNCTION": _no_cache_for_worker,
        "WHITENOISE_MIMETYPES": {".webmanifest": "application/manifest+json"},
    }
