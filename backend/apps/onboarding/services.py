"""Business sign-up (PRD §7.1, ADR-046).

Top-layer orchestration: creates a tenant with its organisation, plan, roles, owner, first
branch, first register and the owner's device in one transaction.
"""

from django.conf import settings
from django.db import transaction

from apps.access_control import services as access
from apps.accounts import services as accounts
from apps.audit import services as audit
from apps.expenses import services as expenses
from apps.organisations import services as orgs
from apps.platform_core.context import tenant_context
from apps.platform_core.errors import PermissionDeniedError
from apps.subscriptions import services as subscriptions


def signup_allowed():
    """Shared cloud: open. Dedicated/local/hybrid: only to create the single first tenant."""
    return getattr(settings, "SIGNUP_OPEN", False) or orgs.tenant_count() == 0


@transaction.atomic
def signup(
    *,
    business_name,
    owner_name,
    password,
    device,
    email=None,
    phone=None,
    currency="GHS",
    timezone="Africa/Accra",
    branch_name="Main branch",
    register_name="Till 1",
):
    if not signup_allowed():
        raise PermissionDeniedError(
            "This installation does not accept new businesses.", code="signup_closed"
        )
    user = accounts.create_user(
        password=password, email=email, phone=phone, display_name=owner_name
    )
    tenant = orgs.create_tenant(name=business_name, deployment_mode=settings.DEPLOYMENT_MODE)
    with tenant_context(tenant):
        subscriptions.subscribe(subscriptions.DEFAULT_PLAN_CODE)
        organisation = orgs.create_organisation(
            legal_name=business_name, currency=currency, timezone=timezone
        )
        access.copy_role_templates()
        owner = accounts.create_membership(user=user, organisation=organisation)
        audit.record(
            action="tenant.created",
            target_type="tenant",
            target_id=tenant.id,
            actor=owner,
            after={"name": tenant.name, "deployment_mode": tenant.deployment_mode},
        )
        access.grant_owner(owner)
        branch = orgs.create_branch(
            actor=owner, organisation=organisation, code="MAIN", name=branch_name
        )
        register = orgs.create_register(actor=owner, branch=branch, code="R1", name=register_name)
        expenses.create_default_categories(actor=owner)
        dev = accounts.register_device(membership=owner, register_id=register.id, **device)
        tokens = accounts.issue_tokens(device=dev, membership=owner)
    return {
        **tokens,
        "organisation_id": organisation.id,
        "branch_id": branch.id,
        "register_id": register.id,
    }
