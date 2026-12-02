"""Project-wide 404/500 handlers: problem+json, matching the API's error format
(contracts/errors.json), instead of Django's HTML pages."""

import json

from django.http import HttpResponse

PROBLEM = "application/problem+json"


def _problem(status, code, title):
    body = {"type": "about:blank", "status": status, "code": code, "title": title}
    return HttpResponse(json.dumps(body), status=status, content_type=PROBLEM)


def not_found(request, exception=None):
    return _problem(404, "not_found", "Not found")


def server_error(request):
    return _problem(500, "server_error", "Something went wrong on the server")
