from django.conf import settings
from django.db import models


class StaffCode(models.Model):
    """A staff member's authenticator-app secret, sealed with the vault key (ADR-058), plus
    what stops guessing and replay: the last time step used and failed sign-ins."""

    user = models.OneToOneField(
        settings.AUTH_USER_MODEL, on_delete=models.PROTECT, related_name="staff_code"
    )
    key_id = models.CharField(max_length=32)
    sealed = models.TextField()
    confirmed = models.BooleanField(default=False)
    last_step = models.BigIntegerField(default=-1)
    failed_attempts = models.PositiveIntegerField(default=0)
    locked_until = models.DateTimeField(null=True, blank=True)
    created_at = models.DateTimeField(auto_now_add=True)

    def __str__(self):
        return f"Sign-in code for {self.user}"

    @staticmethod
    def purpose(user_id):
        return f"staff:{user_id}:totp"
