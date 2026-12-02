"""Shared cloud (Mobile POS): many tenants, open sign-up (doc 07 §3)."""

from .base import *  # noqa: F403

DEPLOYMENT_MODE = "shared"
SIGNUP_OPEN = True
