"""Base models shared by every domain module (doc 05 §1)."""

from django.db import models

from .context import TenantContextMissing, current_tenant_id, in_platform_scope, platform_scope
from .ids import uuid7

MONEY_MAX_DIGITS = 18
MONEY_DECIMAL_PLACES = 4


class MoneyField(models.DecimalField):
    """Monetary amount. Always Decimal, never float (ADR-031). Pair with a currency field."""

    def __init__(self, *args, **kwargs):
        kwargs.setdefault("max_digits", MONEY_MAX_DIGITS)
        kwargs.setdefault("decimal_places", MONEY_DECIMAL_PLACES)
        super().__init__(*args, **kwargs)


class UUIDModel(models.Model):
    id = models.UUIDField(primary_key=True, default=uuid7, editable=False)

    class Meta:
        abstract = True


class TimestampedModel(models.Model):
    created_at = models.DateTimeField(auto_now_add=True)
    updated_at = models.DateTimeField(auto_now=True)

    class Meta:
        abstract = True


class TenantScopedQuerySet(models.QuerySet):
    pass


class TenantScopedManager(models.Manager.from_queryset(TenantScopedQuerySet)):
    """Default manager for tenant-owned models: always filtered by the tenant in context.

    Raises TenantContextMissing when no tenant is set, so a forgotten scope fails loudly
    instead of leaking another tenant's rows.
    """

    def get_queryset(self):
        qs = super().get_queryset()
        tenant_id = current_tenant_id()
        if tenant_id is not None:
            return qs.filter(tenant_id=tenant_id)
        if in_platform_scope():
            return qs
        raise TenantContextMissing(f"{self.model.__name__}.objects used without a tenant context")


class TenantOwnedModel(UUIDModel, TimestampedModel):
    tenant = models.ForeignKey(
        "organisations.Tenant", on_delete=models.PROTECT, related_name="+", editable=False
    )

    objects = TenantScopedManager()
    all_tenants = models.Manager()  # noqa: DJ012  explicit unscoped access, platform code only

    class Meta:
        abstract = True
        base_manager_name = "all_tenants"

    def save(self, *args, **kwargs):
        context_tenant = current_tenant_id()
        if self.tenant_id is None:
            if context_tenant is None:
                raise TenantContextMissing(f"Cannot save {type(self).__name__} without a tenant")
            self.tenant_id = context_tenant
        elif context_tenant is not None and self.tenant_id != context_tenant:
            raise TenantContextMissing(
                f"{type(self).__name__} belongs to another tenant than the one in context"
            )
        super().save(*args, **kwargs)


def taken_anywhere(model, **lookup):
    """Is a device-made id (or other globally unique value) already used by any business?

    Ids are global (UUIDv7, ADR-042), so a clash with another business's record must be
    refused like one with this business's, and with the same words, so nothing about the
    other business leaks. Platform scope, because row-level security hides the other
    business's row (spike S5): without it the insert would hit the unique index instead and
    fail the whole sync batch.
    """
    with platform_scope():
        return model.all_tenants.filter(**lookup).exists()


# ---------------------------------------------------------------- change sequence (ADR-049)


class ChangeCounter(models.Model):
    """Single row holding the last change number handed out.

    Every save of a synced model takes the next number, so devices can pull "everything
    changed since N". The counter row is locked for the rest of the writing transaction.
    On SQLite writes are serialised anyway; on PostgreSQL this becomes a sequence plus the
    safe-watermark rule (doc 06 §5.2).
    """

    id = models.PositiveSmallIntegerField(primary_key=True, default=1)
    value = models.PositiveBigIntegerField(default=0)

    def __str__(self):
        return f"change counter @ {self.value}"


def next_change_seq():
    from django.db import transaction

    with transaction.atomic():
        counter, _ = ChangeCounter.objects.select_for_update().get_or_create(pk=1)
        counter.value += 1
        counter.save(update_fields=["value"])
        return counter.value


def hold_change_counter():
    """Take the change counter's lock now, before other locks (step 4B, spike S7).

    Every write that bumps the counter holds its row lock until commit, so writers queue on
    it anyway. A transaction that locked a stock level *before* reaching the counter could
    deadlock with one that holds the counter and wants that level (two tills selling the
    same items in a different order). Taking the counter first removes that cycle and costs
    nothing: the writers were already serialised on it."""
    from django.db import transaction

    with transaction.atomic():
        ChangeCounter.objects.select_for_update().get_or_create(pk=1)


class VersionedModel(models.Model):
    """Synced model: `server_version` is set from the change counter on every save.

    Do not use QuerySet.update() on these models; it would skip the version bump and
    devices would never pull the change.
    """

    server_version = models.PositiveBigIntegerField(default=0, db_index=True, editable=False)

    class Meta:
        abstract = True

    def save(self, *args, **kwargs):
        self.server_version = next_change_seq()
        update_fields = kwargs.get("update_fields")
        if update_fields is not None:
            kwargs["update_fields"] = {*update_fields, "server_version"}
        super().save(*args, **kwargs)


# ---------------------------------------------------------------- append-only ledgers


class AppendOnlyError(RuntimeError):
    pass


class AppendOnlyQuerySet(TenantScopedQuerySet):
    def update(self, **kwargs):
        raise AppendOnlyError(f"{self.model.__name__} rows cannot be updated")

    def delete(self):
        raise AppendOnlyError(f"{self.model.__name__} rows cannot be deleted")


class AppendOnlyTenantManager(TenantScopedManager):
    _queryset_class = AppendOnlyQuerySet


class AppendOnlyModel(models.Model):
    """Ledger rows are written once. Corrections are new rows (ADR-032).

    Pair with platform_core.db.append_only_operation(table) in the model's migration so the
    database refuses UPDATE/DELETE too.
    """

    class Meta:
        abstract = True

    def save(self, *args, **kwargs):
        if not self._state.adding:
            raise AppendOnlyError(f"{type(self).__name__} rows cannot be updated")
        super().save(*args, **kwargs)

    def delete(self, *args, **kwargs):
        raise AppendOnlyError(f"{type(self).__name__} rows cannot be deleted")
