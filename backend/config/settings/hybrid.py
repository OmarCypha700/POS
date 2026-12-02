"""Hybrid local server that syncs upstream to a cloud tenant (doc 06 §9)."""

from .base import *  # noqa: F403
from .base import env

DEPLOYMENT_MODE = "hybrid"
SIGNUP_OPEN = False
UPSTREAM_SYNC_URL = env("UPSTREAM_SYNC_URL")
