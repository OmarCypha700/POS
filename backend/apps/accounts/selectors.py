"""Tenant-scoped reads other modules may use."""

from apps.platform_core.context import platform_scope

from .models import Device, Membership


def active_staff_count():
    """Counted the same way as the staff limit (accounts.services)."""
    return Membership.objects.filter(status=Membership.Status.ACTIVE).count()


def active_device_count():
    """Counted the same way as the devices limit (accounts.services)."""
    return Device.objects.filter(status=Device.Status.ACTIVE).count()


def get_membership(membership_id):
    """An active member of this business, or None."""
    if not membership_id:
        return None
    return (
        Membership.objects.select_related("user")
        .filter(pk=membership_id, status=Membership.Status.ACTIVE)
        .first()
    )


def belongs_to_other_business(user, tenant_id):
    """True when this person's account is also used for another business. Platform scope:
    row-level security hides other businesses' memberships (step 8.2). Only yes or no
    comes back, never which business."""
    with platform_scope():
        return Membership.all_tenants.filter(user=user).exclude(tenant_id=tenant_id).exists()


def active_memberships():
    return Membership.objects.select_related("user").filter(status=Membership.Status.ACTIVE)


def member_names(membership_ids):
    """{membership id: the person's name} for reports (step 4.9). Includes people who have
    since left, so old records keep their name."""
    ids = {i for i in membership_ids if i}
    rows = Membership.objects.filter(pk__in=ids).values_list("id", "user__display_name")
    return {member_id: name or "Unnamed" for member_id, name in rows}


def audit_names():
    """Name lookups for the audit log (step 5.3): {kind: fn(ids) -> {id: name}}."""

    def users(ids):
        from .models import User

        return dict(User.objects.filter(pk__in=ids).values_list("id", "display_name"))

    def devices(ids):
        rows = Device.objects.filter(pk__in=ids).values_list("id", "label")
        return {i: label or "unnamed device" for i, label in rows}

    return {"person": member_names, "membership": member_names, "user": users, "device": devices}
