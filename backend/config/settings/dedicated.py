"""Dedicated Business POS instance: exactly one tenant (doc 07 §4)."""

from .base import *  # noqa: F403

DEPLOYMENT_MODE = "dedicated"
SIGNUP_OPEN = False  # only the first (bootstrap) tenant may be created
