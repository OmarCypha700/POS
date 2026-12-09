"""Enumerate the project's URL patterns for generic security tests."""

from dataclasses import dataclass

from django.urls import URLPattern, URLResolver, get_resolver


@dataclass
class Route:
    name: str
    path: str
    kwargs: list
    view_class: type
    methods: dict  # HTTP method (lowercase) -> action name or method name


def _view_class(callback):
    return getattr(callback, "cls", None) or getattr(callback, "view_class", None)


def _methods(callback, view_class):
    names = getattr(view_class, "http_method_names", [])
    actions = getattr(callback, "actions", None)
    if actions:
        # The router maps every standard method; the view's http_method_names decides
        # which are served (others return 405 before any permission check).
        # DRF adds "head" to this map on the first GET; HEAD is answered as GET anyway.
        return {m: a for m, a in actions.items() if m in names and m not in ("options", "head")}
    return {m: m for m in names if m not in ("options", "head") and hasattr(view_class, m)}


def iter_routes(patterns=None, prefix=""):
    patterns = get_resolver().url_patterns if patterns is None else patterns
    for entry in patterns:
        if isinstance(entry, URLResolver):
            yield from iter_routes(entry.url_patterns, prefix + str(entry.pattern))
        elif isinstance(entry, URLPattern):
            view_class = _view_class(entry.callback)
            if view_class is None:
                continue
            yield Route(
                name=entry.name,
                path=prefix + str(entry.pattern),
                kwargs=list(entry.pattern.regex.groupindex),
                view_class=view_class,
                methods=_methods(entry.callback, view_class),
            )


def api_routes():
    return [r for r in iter_routes() if r.path.startswith("api/")]
