"""Read-only queries other modules may use (step 5.3)."""

from .models import Permission, Role


def audit_names():
    """Name lookups for the audit log: roles by name, permissions in plain words."""
    return {
        "role": lambda ids: dict(Role.objects.filter(pk__in=ids).values_list("id", "name")),
        "permission": lambda codes: dict(
            Permission.objects.filter(pk__in=codes).values_list("code", "description")
        ),
    }
