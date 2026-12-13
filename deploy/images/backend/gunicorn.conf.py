"""gunicorn settings for the backend image (step 8.1, ADR-055)."""

import os

# The container listens on its own network; installed directly (ADR-060), only on 127.0.0.1.
bind = os.environ.get("GUNICORN_BIND", "0.0.0.0:8000")
# Sync workers: each request runs in one transaction (ATOMIC_REQUESTS). The count comes from
# the customer's compose file until the S8 measurements (step 8.9) set it per plan.
workers = int(os.environ.get("GUNICORN_WORKERS", "3"))
worker_class = "sync"
timeout = 60
graceful_timeout = 30
keepalive = 5
# Recycle workers now and then so a slow leak can never grow without limit.
max_requests = 1000
max_requests_jitter = 100
# Only Caddy can reach the container (its own network per customer), so its
# X-Forwarded-* headers are trusted.
forwarded_allow_ips = "*"
# The app logs one JSON line per request itself (RequestContextMiddleware).
accesslog = None
errorlog = "-"
loglevel = "warning"
# The container's file system is read-only; worker heartbeat files go to the tmpfs.
worker_tmp_dir = "/tmp"  # noqa: S108  the container's private tmpfs
