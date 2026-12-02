"""Structured JSON logging with correlation and tenant ids (doc 07 §8).

Never log secrets, tokens, passwords, card data, names or contact details.
"""

import json
import logging
from datetime import UTC, datetime

from .context import current_correlation_id, current_tenant_id


class RequestContextFilter(logging.Filter):
    def filter(self, record):
        record.correlation_id = current_correlation_id()
        tenant_id = current_tenant_id()
        record.tenant_id = str(tenant_id) if tenant_id else None
        return True


class JsonFormatter(logging.Formatter):
    _extra_fields = ("method", "path", "status", "duration_ms", "event")

    def format(self, record):
        payload = {
            "ts": datetime.fromtimestamp(record.created, tz=UTC).isoformat(),
            "level": record.levelname,
            "logger": record.name,
            "msg": record.getMessage(),
            "correlation_id": getattr(record, "correlation_id", None),
            "tenant_id": getattr(record, "tenant_id", None),
        }
        for field in self._extra_fields:
            if hasattr(record, field):
                payload[field] = getattr(record, field)
        if record.exc_info:
            payload["exc"] = self.formatException(record.exc_info)
        return json.dumps(payload, default=str)
