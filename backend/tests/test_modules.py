"""Step M.0 (doc 27): which modules a business has in force."""

import pytest

from apps.access_control.models import Permission
from apps.organisations import modules
from apps.organisations import services as orgs
from apps.organisations.models import Organisation
from apps.platform_core.context import tenant_context

SHIFTS_PLAN = {"defaults.shifts_on": True, "features.labels": True}


def on(choices, entitlements=SHIFTS_PLAN):
    return {key for key, state in modules.resolve(choices, entitlements).items() if state.on}


def test_with_no_choices_everything_the_plan_has_is_on():
    # Except what starts off: the customer screen, until the owner turns it on (doc 29).
    assert on({}) == set(modules.BY_KEY) - {"customer_display", "batches"}
    assert on({"customer_display": True, "batches": True}) == set(modules.BY_KEY)


def test_the_plan_limits_what_can_be_on():
    states = modules.resolve({"labels": True}, {})
    assert not states["labels"].allowed and not states["labels"].on
    assert states["labels"].choice is True  # kept for when the plan allows it


def test_till_shifts_take_their_default_from_the_plan():
    assert "shifts" not in on({}, {"defaults.shifts_on": False})
    assert "shifts" in on({"shifts": True}, {"defaults.shifts_on": False})
    assert "shifts" not in on({"shifts": False})


def test_the_owner_can_turn_a_module_off():
    assert on({}) - on({"expenses": False}) == {"expenses"}


def test_a_module_is_off_without_the_one_it_needs():
    states = modules.resolve({"customers": False, "credit": True}, SHIFTS_PLAN)
    assert not states["customers"].on and not states["credit"].on
    assert states["credit"].choice is True  # comes back with customers


def test_a_value_that_is_not_yes_or_no_is_no_choice():
    states = modules.resolve({"expenses": "false"}, SHIFTS_PLAN)
    assert states["expenses"].choice is None and states["expenses"].on


def test_each_module_is_listed_after_what_it_needs():
    seen = set()
    for module in modules.MODULES:
        assert set(module.requires) <= seen, module.key
        seen.add(module.key)


@pytest.mark.django_db
def test_every_permission_listed_exists_and_belongs_to_one_module():
    listed = [code for module in modules.MODULES for code in module.permissions]
    assert len(listed) == len(set(listed))
    assert set(listed) <= set(Permission.objects.values_list("code", flat=True))


def test_a_new_business_has_no_choices_and_follows_its_plan(make_business):
    free = make_business(plan=None)
    paid = make_business()
    for business, shifts in ((free, False), (paid, True)):
        with tenant_context(business.tenant_id):
            org = Organisation.objects.get(pk=business.organisation_id)
            assert org.modules == {} and org.business_type == ""
            assert modules.is_on("shifts", org) is shifts
            assert orgs.shifts_on(org) is shifts
            assert modules.is_on("credit", org)


def test_choices_are_read_from_the_business_in_context(make_business):
    mine, other = make_business(), make_business()
    with tenant_context(mine.tenant_id):
        org = Organisation.objects.get(pk=mine.organisation_id)
        org.modules = {"expenses": False}
        org.use_shifts = False
        org.save()
        assert not modules.is_on("expenses")
        assert not modules.is_on("shifts")
    with tenant_context(other.tenant_id):
        assert modules.is_on("expenses")
        assert modules.is_on("shifts")


@pytest.mark.django_db
def test_no_permission_of_a_module_is_left_out_of_it():
    """A permission added later under a module's prefix would still work with the module off."""
    listed = {code for module in modules.MODULES for code in module.permissions}
    prefixes = ("customers.", "expenses.", "purchasing.", "labels.", "inventory.transfer.")
    codes = Permission.objects.values_list("code", flat=True)
    assert {code for code in codes if code.startswith(prefixes)} <= listed
