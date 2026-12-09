import json

import jsonschema
from django.http import JsonResponse
from django.views.decorators.csrf import csrf_exempt
from django.views.decorators.http import require_POST

from . import services

MAX_BYTES = 4096


def _problem(status, code):
    return JsonResponse({"code": code}, status=status)


@csrf_exempt  # called by installations with a bearer token, never by a browser
@require_POST
def check_in(request):
    """POST /api/check-in from an installation: its health in, its licence out."""
    header = request.headers.get("Authorization", "")
    token = header[7:].strip() if header.startswith("Bearer ") else ""
    installation = services.installation_for(token)
    if installation is None:
        return _problem(401, "unknown_installation")
    if len(request.body) > MAX_BYTES:
        return _problem(413, "too_large")
    try:
        payload = json.loads(request.body)
        reply = services.check_in(installation, payload, request=request)
    except (ValueError, jsonschema.ValidationError):
        return _problem(400, "not_a_check_in")
    return JsonResponse(reply)
