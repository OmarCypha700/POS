"""Local server (single site, offline-capable): one tenant (doc 07 §6)."""

from .base import *  # noqa: F403

DEPLOYMENT_MODE = "local"
SIGNUP_OPEN = False
