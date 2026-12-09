"""Manage the vault key file (VAULT_KEY_FILE), on the control centre's server.

    vault_key create     make the key file (refuses if it exists)
    vault_key add        add a new current key; old values still open with the old key
    vault_key rotate     re-seal every stored secret with the current key
    vault_key check      open every stored secret, to prove the key file is right

The key file must be backed up apart from the database: without it nothing stored opens.
"""

import getpass
import os
from datetime import UTC, datetime
from pathlib import Path

from django.conf import settings
from django.core.management.base import BaseCommand, CommandError
from django.db import transaction

from cc.core import crypto
from cc.staff.models import StaffCode
from cc.stafflog.services import record
from cc.vault.models import Secret


def _new_id():
    return datetime.now(UTC).strftime("k%Y%m%d-%H%M%S")


def _sealed_rows():
    for secret in Secret.objects.select_related("installation"):
        yield secret, secret.purpose()
    for code in StaffCode.objects.all():
        yield code, StaffCode.purpose(code.user_id)


class Command(BaseCommand):
    help = "Create, extend, rotate or check the vault key file."

    def add_arguments(self, parser):
        parser.add_argument("action", choices=["create", "add", "rotate", "check"])

    def handle(self, action, **options):
        path = Path(settings.VAULT_KEY_FILE)
        by = f"server:{getpass.getuser()}"
        if action == "create":
            if path.exists():
                raise CommandError(f"{path} already exists. Use `add` for a new key.")
            path.parent.mkdir(parents=True, exist_ok=True)
            fd = os.open(path, os.O_WRONLY | os.O_CREAT | os.O_EXCL, 0o600)
            with os.fdopen(fd, "w", encoding="ascii") as f:
                f.write(crypto.new_key_line(_new_id()) + "\n")
            self.stdout.write(f"Created {path}. Back it up apart from the database.")
        elif action == "add":
            crypto.keys()  # the file must already be readable and valid
            with open(path, "a", encoding="ascii") as f:
                f.write(crypto.new_key_line(_new_id()) + "\n")
            record(by, "vault.key_added")
            self.stdout.write("Added a new current key. Run `vault_key rotate` next.")
        elif action == "rotate":
            current, moved = crypto.current_key_id(), 0
            with transaction.atomic():
                for row, purpose in _sealed_rows():
                    if row.key_id != current:
                        value = crypto.open_sealed(row.key_id, row.sealed, purpose)
                        row.key_id, row.sealed = crypto.seal(value, purpose)
                        row.save(update_fields=["key_id", "sealed"])
                        moved += 1
                record(by, "vault.rotated", reason=f"{moved} values re-sealed with {current}")
            self.stdout.write(
                f"{moved} values now use key {current}. Older keys can be removed from the "
                "file once its backup is updated."
            )
        else:
            bad = []
            for row, purpose in _sealed_rows():
                try:
                    crypto.open_sealed(row.key_id, row.sealed, purpose)
                except crypto.VaultError as exc:
                    bad.append(f"{row}: {exc}")
            if bad:
                raise CommandError("These don't open:\n" + "\n".join(bad))
            self.stdout.write("Every stored secret opens with the key file.")
