"""Event schemas (contracts/sync/*.schema.json) and their handlers."""

import json
from functools import cache
from pathlib import Path

from django.conf import settings
from jsonschema import Draft202012Validator, FormatChecker

# (type, schema version) -> schema file in contracts/sync/
EVENT_SCHEMAS = {
    ("sale.completed", 1): "sale.completed.v1.schema.json",  # still accepted (older apps)
    ("sale.completed", 2): "sale.completed.v2.schema.json",  # adds the seller (ADR-050)
    ("sale.completed", 3): "sale.completed.v3.schema.json",  # MoMo/card/bank, split (3.1)
    ("sale.completed", 4): "sale.completed.v4.schema.json",  # credit + customer (3.3)
    ("customer.created", 1): "customer.created.v1.schema.json",
    ("customer.payment_recorded", 1): "customer.payment_recorded.v1.schema.json",
    ("expense.recorded", 1): "expense.recorded.v1.schema.json",  # step 3.4
    # Step 4.1: till shifts. The newer sale, payment and expense versions add `shift_id`.
    ("sale.completed", 5): "sale.completed.v5.schema.json",
    # Step 4.3: discounts and the approvals a sale relies on.
    ("sale.completed", 6): "sale.completed.v6.schema.json",
    ("customer.payment_recorded", 2): "customer.payment_recorded.v2.schema.json",
    ("expense.recorded", 2): "expense.recorded.v2.schema.json",
    ("shift.opened", 1): "shift.opened.v1.schema.json",
    ("cash.movement_recorded", 1): "cash.movement_recorded.v1.schema.json",
    ("shift.closed", 1): "shift.closed.v1.schema.json",
    # Step 4.4: voids and returns.
    ("sale.voided", 1): "sale.voided.v1.schema.json",
    ("sale.returned", 1): "sale.returned.v1.schema.json",
    # Step 4.5: an approval may be signed by a manager on a till without internet.
    ("sale.completed", 7): "sale.completed.v7.schema.json",
    ("sale.voided", 2): "sale.voided.v2.schema.json",
    ("sale.returned", 2): "sale.returned.v2.schema.json",
    # Step 6.3: a tender may name the provider payment that paid it.
    ("sale.completed", 8): "sale.completed.v8.schema.json",
    # Doc 30: a line may name the batches it was taken from.
    ("sale.completed", 9): "sale.completed.v9.schema.json",
    # Step 6.4: a refund may go back through the provider, to the payment it names.
    ("sale.voided", 3): "sale.voided.v3.schema.json",
    ("sale.returned", 3): "sale.returned.v3.schema.json",
    # Step 7.5: the cash drawer opened by the till (with a cash sale, or without a sale).
    ("drawer.opened", 1): "drawer.opened.v1.schema.json",
}


@cache
def validator_for(event_type, version):
    filename = EVENT_SCHEMAS.get((event_type, version))
    if filename is None:
        return None
    schema = json.loads((Path(settings.CONTRACTS_DIR) / "sync" / filename).read_text("utf-8"))
    Draft202012Validator.check_schema(schema)
    return Draft202012Validator(schema, format_checker=FormatChecker())


def first_error(validator, instance):
    """Human-readable first validation error, or None if valid."""
    errors = sorted(validator.iter_errors(instance), key=lambda e: list(e.absolute_path))
    if not errors:
        return None
    error = errors[0]
    where = "/".join(str(p) for p in error.absolute_path) or "(event)"
    return f"{where}: {error.message}"
