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
