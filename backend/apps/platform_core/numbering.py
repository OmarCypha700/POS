"""Human-readable record numbers per business: TR-000001, ST-000001, PO-000001…"""

from django.db import IntegrityError, transaction

from .errors import DomainError


def _next_number(model, prefix):
    last = model.objects.filter(number__startswith=f"{prefix}-").order_by("-number").first()
    n = int(last.number.split("-")[1]) + 1 if last else 1
    return f"{prefix}-{n:06d}"


def create_numbered(model, prefix, **fields):
    """Create a record with the next free number. Two people saving at once both try the
    same number; the model's unique (tenant, number) constraint stops the second, which
    retries inside a savepoint."""
    for _ in range(5):
        try:
            with transaction.atomic():
                return model.objects.create(number=_next_number(model, prefix), **fields)
        except IntegrityError:
            continue
    raise DomainError("Could not number this record. Try again.", code="busy", status_code=409)
