"""Manage the licence signing key file (LICENCE_KEY_FILE), on the control centre's server.

    licence_key create   make the key file (refuses if it exists)
    licence_key add      add the next key. Ship its public key in a POS release FIRST:
                         from this moment new licences are signed with it
    licence_key public   print every public key, for the POS's licence_keys.py

The private keys never leave this server. Back the file up apart from the database.
"""

import getpass
import os
from datetime import UTC, datetime
from pathlib import Path

from django.conf import settings
from django.core.management.base import BaseCommand, CommandError

from cc.core import signing
from cc.stafflog.services import record


def _new_kid():
    return datetime.now(UTC).strftime("cc-%Y%m%d-%H%M%S")


class Command(BaseCommand):
    help = "Create or extend the licence signing key file, or print its public keys."

    def add_arguments(self, parser):
        parser.add_argument("action", choices=["create", "add", "public"])

    def handle(self, action, **options):
        path = Path(settings.LICENCE_KEY_FILE)
        by = f"server:{getpass.getuser()}"
        if action == "create":
            if path.exists():
                raise CommandError(f"{path} already exists. Use `add` for the next key.")
            path.parent.mkdir(parents=True, exist_ok=True)
            fd = os.open(path, os.O_WRONLY | os.O_CREAT | os.O_EXCL, 0o600)
            with os.fdopen(fd, "w", encoding="ascii") as f:
                f.write(signing.new_key_line(_new_kid()) + "\n")
            record(by, "licence.key_created")
            self.stdout.write(f"Created {path}. Back it up apart from the database.")
        elif action == "add":
            signing.keys()  # the file must already be readable and valid
            with open(path, "a", encoding="ascii") as f:
                f.write(signing.new_key_line(_new_kid()) + "\n")
            record(by, "licence.key_added")
            self.stdout.write("Added the next key: new licences are now signed with it.")
        else:
            for kid, public in signing.public_keys().items():
                self.stdout.write(f'    "{kid}": "{public}",')
