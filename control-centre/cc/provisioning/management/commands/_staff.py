"""Shared by the provisioning commands: who is running them, and their code."""

import getpass
import sys

from django.contrib.auth import get_user_model
from django.core.management.base import CommandError


def staff_member(username):
    user = get_user_model().objects.filter(username__iexact=username, is_active=True).first()
    if user is None:
        raise CommandError(f"No active staff member called {username}.")
    return user


def ask_code(username):
    """Asked on the terminal, never taken from the command line (it would sit in the shell's
    history). getpass reads the terminal even when stdout is piped to ssh."""
    return getpass.getpass(f"{username}, a new code from your authenticator app: ").strip()


def refuse_terminal():
    """A spec with secrets goes down a pipe, not onto a screen."""
    if sys.stdout.isatty():
        raise CommandError(
            "This prints secrets: pipe it to provision.py over ssh (see --help), "
            "never to the screen."
        )
