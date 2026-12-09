from django.db import models

from cc.core import crypto
from cc.registry.models import Installation


class Secret(models.Model):
    """One secret of one installation, sealed with the vault key (cc.core.crypto). The value
    is never stored or shown in the clear; reading it needs a fresh code and is logged."""

    class Name(models.TextChoices):
        DJANGO_SECRET_KEY = "django_secret_key", "Django secret key"
        DB_MIGRATE_PASSWORD = "db_migrate_password", "Database password (migration role)"
        DB_RUNTIME_PASSWORD = "db_runtime_password", "Database password (runtime role)"
        BACKUP_PASSPHRASE = "backup_passphrase", "Backup encryption passphrase"
        STORAGE_ACCESS_KEY = "storage_access_key", "Backup storage access key"
        # Added for provisioning (step 8.5).
        MFA_KEY = "mfa_key", "Two-step sign-in key"
        PAYMENTS_KEY = "payments_key", "Payment settings key"
        CHECK_IN_TOKEN = "check_in_token", "Check-in token"
        OWNER_FIRST_PASSWORD = "owner_first_password", "Owner's first password"

    installation = models.ForeignKey(Installation, on_delete=models.PROTECT, related_name="secrets")
    name = models.CharField(max_length=40, choices=Name)
    key_id = models.CharField(max_length=32, editable=False)
    sealed = models.TextField(editable=False)
    created_at = models.DateTimeField(auto_now_add=True)
    updated_at = models.DateTimeField(auto_now=True)

    class Meta:
        ordering = ["installation__slug", "name"]
        constraints = [
            models.UniqueConstraint(fields=["installation", "name"], name="one_secret_per_name")
        ]
        permissions = [("reveal_secret", "Can show a secret's value")]

    def __str__(self):
        return f"{self.installation} · {self.get_name_display()}"

    def purpose(self):
        return f"installation:{self.installation.installation_id}:{self.name}"

    def set_value(self, value):
        self.key_id, self.sealed = crypto.seal(value, self.purpose())

    def value(self):
        return crypto.open_sealed(self.key_id, self.sealed, self.purpose())
