import logging
import re
import time

from .context import (
    reset_correlation_id,
    reset_current_tenant,
    set_correlation_id,
    set_current_tenant,
)
from .ids import uuid7

logger = logging.getLogger("acpos.request")
_VALID_REQUEST_ID = re.compile(r"^[A-Za-z0-9\-]{8,64}$")


class RequestContextMiddleware:
    """Sets a correlation id, clears tenant context per request, logs one line per request."""

    def __init__(self, get_response):
        self.get_response = get_response

    def __call__(self, request):
        incoming = request.headers.get("X-Request-ID", "")
        correlation_id = incoming if _VALID_REQUEST_ID.match(incoming) else str(uuid7())
        cid_token = set_correlation_id(correlation_id)
        tenant_token = set_current_tenant(None)
        started = time.perf_counter()
        try:
            response = self.get_response(request)
            response["X-Request-ID"] = correlation_id
            logger.info(
                "request",
                extra={
                    "method": request.method,
                    "path": request.path,
                    "status": response.status_code,
                    "duration_ms": round((time.perf_counter() - started) * 1000, 1),
                },
            )
            return response
        finally:
            reset_current_tenant(tenant_token)
            reset_correlation_id(cid_token)
