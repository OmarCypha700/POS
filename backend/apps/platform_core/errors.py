"""Domain errors and the RFC 9457 problem+json exception handler (doc 05 §5).

Error `code` values are stable and listed in contracts/errors.json.
"""

from rest_framework import exceptions as drf_exceptions
from rest_framework import status
from rest_framework.response import Response

PROBLEM_CONTENT_TYPE = "application/problem+json"


class DomainError(Exception):
    status_code = status.HTTP_400_BAD_REQUEST
    code = "domain_error"
    title = "Request could not be completed"

    def __init__(self, detail=None, *, code=None, status_code=None, extra=None):
        super().__init__(detail or self.title)
        self.detail = detail or self.title
        if code:
            self.code = code
        if status_code:
            self.status_code = status_code
        self.extra = extra or {}


class PermissionDeniedError(DomainError):
    status_code = status.HTTP_403_FORBIDDEN
    code = "permission_denied"
    title = "You do not have permission to perform this action"


class EntitlementExceeded(DomainError):
    status_code = status.HTTP_403_FORBIDDEN
    code = "entitlement_exceeded"
    title = "Your plan does not allow this"


class ConflictError(DomainError):
    status_code = status.HTTP_409_CONFLICT
    code = "conflict"
    title = "The request conflicts with the current state"


class NotFoundError(DomainError):
    status_code = status.HTTP_404_NOT_FOUND
    code = "not_found"
    title = "Not found"


_DRF_CODES = {
    drf_exceptions.ValidationError: "validation_error",
    drf_exceptions.NotAuthenticated: "not_authenticated",
    drf_exceptions.AuthenticationFailed: "authentication_failed",
    drf_exceptions.PermissionDenied: "permission_denied",
    drf_exceptions.NotFound: "not_found",
    drf_exceptions.MethodNotAllowed: "method_not_allowed",
    drf_exceptions.NotAcceptable: "not_acceptable",
    drf_exceptions.UnsupportedMediaType: "unsupported_media_type",
    drf_exceptions.Throttled: "throttled",
    drf_exceptions.ParseError: "parse_error",
}


def _problem(status_code, code, title, detail, extra=None):
    body = {"type": "about:blank", "status": status_code, "code": code, "title": title}
    if detail is not None:
        body["detail"] = detail
    if extra:
        body.update(extra)
    return Response(body, status=status_code, content_type=PROBLEM_CONTENT_TYPE)


def problem_exception_handler(exc, context):
    if isinstance(exc, DomainError):
        return _problem(exc.status_code, exc.code, exc.title, str(exc.detail), exc.extra)

    # Imported here: rest_framework.views imports the authentication classes at module load,
    # and those import domain services that import this module.
    from rest_framework.views import exception_handler

    response = exception_handler(exc, context)
    if response is None:
        return None  # unhandled: Django returns 500 and the error is logged

    code = next((c for cls, c in _DRF_CODES.items() if isinstance(exc, cls)), "error")
    if isinstance(exc, drf_exceptions.ValidationError):
        problem = _problem(
            response.status_code,
            code,
            "Validation failed",
            None,
            {"errors": response.data},
        )
    else:
        detail = response.data.get("detail") if isinstance(response.data, dict) else None
        problem = _problem(response.status_code, code, str(detail or ""), str(detail or ""))
    for header in ("WWW-Authenticate", "Retry-After", "Allow"):
        if header in response:
            problem[header] = response[header]
    return problem
