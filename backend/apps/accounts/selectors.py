"""Tenant-scoped reads other modules may use."""

from .models import Device, Membership


def active_staff_count():
    """Counted the same way as the staff limit (accounts.services)."""
    return Membership.objects.filter(status=Membership.Status.ACTIVE).count()


def active_device_count():
    """Counted the same way as the devices limit (accounts.services)."""
    return Device.objects.filter(status=Device.Status.ACTIVE).count()
