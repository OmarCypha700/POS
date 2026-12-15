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
from apps.organisations import modules
from apps.organisations import services as orgs
from apps.platform_core.context import tenant_context
from apps.platform_core.errors import PermissionDeniedError
from apps.subscriptions import services as subscriptions


def signup_allowed():
    """Shared cloud: open. Dedicated/hybrid: only to create the single first tenant. A local
    server never: its business is made by the setup command (step 4B.1)."""
    if getattr(settings, "SIGNUP_OPEN", False):
        return True
    return getattr(settings, "SIGNUP_FIRST_BUSINESS", True) and orgs.tenant_count() == 0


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
    business_type="",
):
    if not signup_allowed():
        raise PermissionDeniedError(
            "This installation does not accept new businesses.", code="signup_closed"
        )
    owner, register = _create_business(
        business_name=business_name,
        owner_name=owner_name,
        password=password,
        email=email,
        phone=phone,
        currency=currency,
        timezone=timezone,
        branch_name=branch_name,
        register_name=register_name,
        business_type=business_type,
    )
    with tenant_context(owner.tenant_id):
        dev = accounts.register_device(membership=owner, register_id=register.id, **device)
        tokens = accounts.issue_tokens(device=dev, membership=owner)
    return {
        **tokens,
        "organisation_id": owner.organisation_id,
        "branch_id": register.branch_id,
        "register_id": register.id,
    }


@transaction.atomic
def setup_installation(
    *,
    business_name,
    owner_name,
    password,
    email=None,
    phone=None,
    plan_code="business",
    currency="GHS",
    timezone="Africa/Accra",
    branch_name="Main branch",
    register_name="Till 1",
    business_type="",
):
    """The single business of a local server, made at install (step 4B.1, decision D-B3):
    the installer chooses the plan, since there is no cloud sign-up. Devices sign in later."""
    if orgs.tenant_count():
        raise PermissionDeniedError("This server already has a business.", code="already_set_up")
    owner, _register = _create_business(
        business_name=business_name,
        owner_name=owner_name,
        password=password,
        email=email,
        phone=phone,
        currency=currency,
        timezone=timezone,
        branch_name=branch_name,
        register_name=register_name,
        plan_code=plan_code,
        business_type=business_type,
    )
    return owner


def _create_business(
    *,
    business_name,
    owner_name,
    password,
    email,
    phone,
    currency,
    timezone,
    branch_name,
    register_name,
    plan_code=subscriptions.DEFAULT_PLAN_CODE,
    business_type="",
):
    user = accounts.create_user(
        password=password, email=email, phone=phone, display_name=owner_name
    )
    tenant = orgs.create_tenant(name=business_name, deployment_mode=settings.DEPLOYMENT_MODE)
    with tenant_context(tenant):
        subscriptions.subscribe(plan_code)
        organisation = orgs.create_organisation(
            legal_name=business_name,
            currency=currency,
            timezone=timezone,
            business_type=business_type,
            modules=modules.starting_switches(business_type),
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
    return owner, register
