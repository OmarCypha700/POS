"""Changing plans, up and down (step 9.5, doc 25 §5.6)."""

from decimal import Decimal
from io import StringIO
from uuid import uuid4

import pytest
from django.core.management import CommandError, call_command

from apps.accounts import services as accounts
from apps.accounts.models import Device, Membership
from apps.audit.models import AuditEvent
from apps.catalogue import services as catalogue
from apps.catalogue.models import Product
from apps.customers import services as customers
from apps.customers.models import Customer
from apps.organisations import modules
from apps.organisations import services as organisations
from apps.organisations.models import Branch, Register
from apps.platform_core.context import tenant_context
from apps.platform_core.errors import EntitlementExceeded
from apps.subscriptions import services as subscriptions
from apps.subscriptions.models import Entitlement, Plan


def change(biz, plan, **options):
    out = StringIO()
    call_command(
        "change_plan",
        biz.tenant_id,
        plan,
        asked_by="Ama (owner)",
        staff="Kwame",
        stdout=out,
        **options,
    )
    return out.getvalue()


def plan_of(biz):
    with tenant_context(biz.tenant_id):
        return subscriptions.current_subscription().plan.code


@pytest.mark.django_db
def test_a_change_is_recorded_in_the_businesss_own_log(make_business):
    biz = make_business()
    start = plan_of(biz)
    other = "business" if start != "business" else "paid_mobile"

    assert "Dry run" in change(biz, other, dry_run=True)
    assert plan_of(biz) == start
    change(biz, other)
    assert plan_of(biz) == other
    with tenant_context(biz.tenant_id):
        event = AuditEvent.objects.get(action="subscription.plan_changed")
    assert event.before == {"plan": start}
    assert event.after == {"plan": other, "asked_by": "Ama (owner)", "staff": "Kwame"}

    with pytest.raises(CommandError, match="already on"):
        change(biz, other)
    with pytest.raises(CommandError, match="Unknown plan"):
        change(biz, "gold")


@pytest.mark.django_db
def test_where_a_licence_decides_the_plan_nothing_is_recorded(make_business, monkeypatch):
    from types import SimpleNamespace

    from apps.subscriptions import licence

    biz = make_business()
    plan = plan_of(biz)
    monkeypatch.setattr(licence, "current", lambda: SimpleNamespace(plan=plan, entitlements=None))
    for asked in (plan, "enterprise"):
        with pytest.raises(CommandError, match="licence"):
            change(biz, asked)
    with tenant_context(biz.tenant_id):
        assert not AuditEvent.objects.filter(action="subscription.plan_changed").exists()


@pytest.mark.django_db
def test_a_frozen_business_keeps_its_plan(make_business):
    from apps.migration import freeze

    biz = make_business()
    start = plan_of(biz)
    freeze.freeze(biz.tenant_id)
    with pytest.raises(CommandError):
        change(biz, "enterprise")
    assert plan_of(biz) == start


# ---- Going down: nothing is deleted, only new additions are blocked, for every limit ------

LIMITS = sorted(
    {
        k
        for plan in subscriptions.SEED_PLANS.values()
        for k in plan["entitlements"]
        if "limits." in k
    }
)


class Records:
    """How one kind of limited record is added, counted, switched off and on again."""

    def __init__(self, add, count, switch=None):
        self.add, self.count, self.switch = add, count, switch


def _branches(n):
    org = organisations.primary_organisation()
    return organisations.create_branch(actor=None, organisation=org, code=f"B{n}", name=f"B{n}")


def _registers(n):
    branch = Branch.objects.order_by("created_at").first()
    return organisations.create_register(actor=None, branch=branch, code=f"X{n}", name=f"X{n}")


def _products(n):
    return catalogue.create_product(actor=None, name=f"Item {n}", price=Decimal("1.00"))


def _staff(n):
    user = accounts.create_user(
        password="Aa1!-long-enough", email=f"p{n}@example.test", display_name=f"P{n}"
    )
    org = organisations.primary_organisation()
    return accounts.create_membership(user=user, organisation=org)


def _devices(n):
    membership = Membership.objects.order_by("created_at").first()
    return accounts.register_device(
        membership=membership, installation_id=str(uuid4()), platform="web"
    )


def _customers(n):
    return customers.create_customer(actor=None, customer_id=uuid4(), name=f"C{n}")[0]


KINDS = {
    "limits.branches": Records(
        _branches,
        lambda: Branch.objects.filter(is_active=True).count(),
        lambda record, on: organisations.update_branch(record, actor=None, is_active=on),
    ),
    "limits.registers": Records(
        _registers,
        lambda: Register.objects.filter(is_active=True).count(),
        lambda record, on: organisations.update_register(record, actor=None, is_active=on),
    ),
    "limits.products": Records(
        _products,
        lambda: Product.objects.filter(is_active=True).count(),
        lambda record, on: catalogue.update_product(record, actor=None, is_active=on),
    ),
    "limits.staff": Records(
        _staff,
        lambda: Membership.objects.filter(status="active").count(),
        lambda record, on: accounts.set_membership_status(
            record, "active" if on else "suspended", actor=None
        ),
    ),
    # A device that was revoked stays revoked, so there is nothing to switch on again.
    "limits.devices": Records(_devices, lambda: Device.objects.filter(status="active").count()),
    "limits.customers": Records(
        _customers, lambda: Customer.objects.filter(is_active=True).count()
    ),
}


def tiny_plan(limit):
    plan = Plan.objects.create(code="tiny", name="Tiny")
    for key in LIMITS:
        Entitlement.objects.create(plan=plan, key=key, value=limit)


@pytest.mark.django_db
@pytest.mark.parametrize("key", LIMITS)
def test_going_down_keeps_everything_and_blocks_only_new_ones(make_business, key):
    biz = make_business()
    kind = KINDS[key]  # a new limit needs its case here
    with tenant_context(biz.tenant_id):
        made = []
        while kind.count() < 3:
            made.append(kind.add(len(made) + 1))
    tiny_plan(2)
    change(biz, "tiny")

    with tenant_context(biz.tenant_id):
        assert kind.count() == 3  # nothing was taken away
        if key == "limits.customers":
            # A customer made at a till is never refused: it is kept and the owner told
            # (doc 13 §4.3).
            _, issues = customers.create_customer(actor=None, customer_id=uuid4(), name="Late")
            assert [i["type"] for i in issues] == ["plan_limit_exceeded"]
            return
        with pytest.raises(EntitlementExceeded):
            kind.add(9)
        if kind.switch is None:
            return
        kind.switch(made[-1], False)
        with pytest.raises(EntitlementExceeded):
            kind.switch(made[-1], True)  # still at the limit
        kind.switch(made[-2], False)
        kind.switch(made[-1], True)  # one place is free
        assert kind.count() == 2


@pytest.mark.django_db
def test_a_module_the_plan_loses_is_named_and_comes_back(make_business):
    """Doc 27 §5.8: the plan hides it; the owner's choice and the records are untouched."""
    biz = make_business()
    if plan_of(biz) != "business":
        change(biz, "business")

    down = change(biz, "free_mobile", dry_run=True)
    assert "Price labels will be hidden. Its records are kept." in down
    assert "Expenses will" not in down  # plans decide only what they include
    change(biz, "free_mobile")
    assert "Price labels will appear." in change(biz, "business", dry_run=True)

    with tenant_context(biz.tenant_id):
        organisation = organisations.primary_organisation()
        modules.set_switches(organisation, {"labels": False}, actor=None)
    assert "Price labels" not in change(biz, "business")  # the owner had turned it off
