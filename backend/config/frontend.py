"""Fallback for browser paths the static frontend does not have as files.

WhiteNoise serves every exported file (including `/route/` -> `route/index.html`). Requests
that reach Django and are not API paths land here:
- `/dashboard` (no slash) redirects to `/dashboard/` when that page exists;
- anything else gets the exported 404 page.
Only enabled when FRONTEND_DIST is configured (demo hosting).
"""

import re
from pathlib import Path

from django.conf import settings
from django.http import FileResponse, HttpResponseNotFound, HttpResponseRedirect

# Next.js requests segment prefetches as `<route>/__next.<seg>.<seg>.__PAGE__.txt` but the
# static export writes `<route>/__next.<seg>/<seg>/__PAGE__.txt` (ADR-033 S1 note).
_SEGMENT_PREFETCH = re.compile(r"^(?P<dir>(?:.*/)?)__next\.(?P<segments>.+)\.txt$")


def _segment_prefetch_file(dist, path):
    match = _SEGMENT_PREFETCH.match(path)
    if not match:
        return None
    segments = match["segments"].split(".")
    candidate = (dist / match["dir"] / ("__next." + "/".join(segments) + ".txt")).resolve()
    if candidate.is_relative_to(dist) and candidate.is_file():
        return candidate
    return None


def frontend_fallback(request, path=""):
    dist = Path(settings.FRONTEND_DIST).resolve()
    prefetch = _segment_prefetch_file(dist, path) if request.method in ("GET", "HEAD") else None
    if prefetch is not None:
        # Same type the other exported .txt payloads are served with.
        return FileResponse(prefetch.open("rb"), content_type="text/plain; charset=utf-8")
    if request.method in ("GET", "HEAD") and path and not path.endswith("/"):
        candidate = (dist / path / "index.html").resolve()
        if candidate.is_relative_to(dist) and candidate.is_file():
            query = request.META.get("QUERY_STRING", "")
            return HttpResponseRedirect(f"/{path}/" + (f"?{query}" if query else ""))
    not_found = dist / "404.html"
    if not_found.is_file():
        response = FileResponse(not_found.open("rb"), content_type="text/html; charset=utf-8")
        response.status_code = 404
        return response
    return HttpResponseNotFound("Not found")
