from django.db import models

GENESIS_HASH = "0" * 64


class AppendOnlyError(RuntimeError):
    pass


class StaffEvent(models.Model):
    """One thing a staff member did. Append-only (model guard plus database triggers), and
    chained by hash so a removed or edited row is noticed (`verify_chain`)."""

    seq = models.PositiveBigIntegerField(unique=True)
    at = models.DateTimeField()
    # The name is copied in: staff accounts are switched off, never deleted, but the log must
    # read the same whatever happens to the account.
    actor = models.CharField(max_length=150)
    action = models.CharField(max_length=64)
    object_type = models.CharField(max_length=64, blank=True)
    object_id = models.CharField(max_length=64, blank=True)
    object_label = models.CharField(max_length=200, blank=True)
    # Names of the fields changed, never their values: some are secrets.
    fields = models.JSONField(default=list, blank=True)
    reason = models.CharField(max_length=500, blank=True)
    ip = models.CharField(max_length=45, blank=True)
    prev_hash = models.CharField(max_length=64)
    hash = models.CharField(max_length=64)

    class Meta:
        ordering = ["-seq"]

    def __str__(self):
        return f"#{self.seq} {self.actor} {self.action} {self.object_label}".strip()

    def save(self, *args, **kwargs):
        if self.pk is not None:
            raise AppendOnlyError("Staff log entries can't be changed.")
        super().save(*args, **kwargs)

    def delete(self, *args, **kwargs):
        raise AppendOnlyError("Staff log entries can't be deleted.")


class LogHead(models.Model):
    """The single row locked while an entry is added, so entries chain in order."""

    last_seq = models.PositiveBigIntegerField(default=0)
    last_hash = models.CharField(max_length=64, default=GENESIS_HASH)

    def __str__(self):
        return f"Staff log head at #{self.last_seq}"
