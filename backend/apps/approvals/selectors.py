"""Read-only queries other modules may use (step 5.3)."""

from apps.accounts import selectors as accounts

from .models import ApprovalDelegation, ApprovalPolicy, ApprovalRequest
from .services import label


def audit_names():
    """Name lookups for the audit log: requests by what was asked, rules by what they cover,
    offline approval keys by whose they are and on which till."""

    def policies(ids):
        rows = ApprovalPolicy.objects.filter(pk__in=ids).values_list("id", "action")
        return {i: label(action).lower() for i, action in rows}

    def keys(ids):
        rows = list(
            ApprovalDelegation.objects.filter(pk__in=ids).values_list(
                "id", "membership_id", "device_id"
            )
        )
        people = accounts.member_names({m for _, m, _ in rows})
        devices = accounts.audit_names()["device"]({d for _, _, d in rows})
        return {
            i: f"{people.get(m, 'someone')} on {devices.get(d, 'a device')}" for i, m, d in rows
        }

    return {
        "approval_request": lambda ids: dict(
            ApprovalRequest.objects.filter(pk__in=ids).values_list("id", "summary")
        ),
        "approval_policy": policies,
        "approval_delegation": keys,
    }
