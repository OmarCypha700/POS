"""The modules a business can switch on and off (doc 27, ADR-062).

A module is in force when the plan allows it, the owner has not turned it off (or, with no
choice made, its default is on) and every module it needs is in force.

A module that is off takes its permissions away in two places only: the API permission
class (platform_core.policy) and the permission list in `/me`, which the screens and offline
tills go by. Roles keep them, and the checks on what tills send still see them, so work done
offline is never refused or flagged.

A module the plan does not include is left to its own plan check, which says so.
"""

from dataclasses import dataclass

from django.db import transaction

from apps.platform_core.errors import (
    ConflictError,
    DomainError,
    EntitlementExceeded,
    NotFoundError,
)
from apps.subscriptions import services as subscriptions

from . import services as orgs
from .models import Organisation


@dataclass(frozen=True)
class Module:
    key: str
    name: str
    description: str
    # The permission codes that mean nothing while the module is off.
    permissions: tuple = ()
    # A plan feature that must be granted (ADR-040); None = every plan has it.
    entitlement: str | None = None
    # With no choice made: the plan's value of this key; None = on.
    default_from: str | None = None
    # With no choice made and no plan value: off, not on (the customer screen, doc 29).
    starts_off: bool = False
    requires: tuple = ()


# A module is listed after the ones it needs.
MODULES = (
    Module(
        "shifts",
        "Till shifts",
        "Each till opens with the cash in the drawer and closes with a count.",
        default_from="defaults.shifts_on",
    ),
    Module(
        "customers",
        "Customers",
        "Keep a list of customers and what they buy.",
        permissions=(
            "customers.customer.view",
            "customers.customer.create",
            "customers.customer.edit",
            "customers.payment.record",
        ),
    ),
    Module(
        "credit",
        "Credit sales",
        "Let a customer take goods now and pay later.",
        permissions=("sales.credit.give",),
        requires=("customers",),
    ),
    Module(
        "expenses",
        "Expenses",
        "Record money the business spends.",
        permissions=(
            "expenses.expense.record",
            "expenses.expense.view",
            "expenses.category.manage",
        ),
    ),
    Module(
        "purchasing",
        "Suppliers and purchasing",
        "Order from suppliers, receive goods and track what you owe.",
        permissions=(
            "purchasing.supplier.view",
            "purchasing.supplier.manage",
            "purchasing.order.manage",
            "purchasing.goods.receive",
            "purchasing.payment.record",
        ),
    ),
    Module(
        "transfers",
        "Stock transfers",
        "Move stock from one branch to another.",
        permissions=("inventory.transfer.send", "inventory.transfer.receive"),
    ),
    Module(
        "batches",
        "Batches and expiry",
        "record batch numbers and expiry dates, and see what is about to expire. "
        "Transfers, stocktakes and adjustments do not move batches yet.",
        starts_off=True,
    ),
    Module(
        "labels",
        "Price labels",
        "Print shelf labels and barcodes.",
        permissions=("labels.label.print", "labels.template.manage"),
        entitlement="features.labels",
    ),
    Module(
        "customer_display",
        "Customer screen",
        "Show the sale, the total and promotions on a second screen facing the customer.",
        starts_off=True,
    ),
    Module(
        "pricing",
        "Pricing assistant",
        "Suggest selling prices for a manager to approve.",
        permissions=("pricing.recommendation.run", "pricing.price_change.approve"),
    ),
)

BY_KEY = {module.key: module for module in MODULES}
PERMISSION_MODULE = {code: module for module in MODULES for code in module.permissions}


@dataclass(frozen=True)
class State:
    module: Module
    allowed: bool  # by the plan or licence
    choice: bool | None  # the owner's; None = not made
    on: bool  # in force

    @property
    def turned_off(self):
        """Allowed by the plan and still not in force: the owner's choice, a module it needs,
        or a default that is off (till shifts on some plans)."""
        return self.allowed and not self.on


def _default_on(module, entitlements):
    if module.default_from is None:
        return not module.starts_off
    return bool(entitlements.get(module.default_from))


def resolve(choices, entitlements):
    """{key: State} from the owner's choices ({key: bool}) and the plan's values."""
    states = {}
    for module in MODULES:
        allowed = module.entitlement is None or bool(entitlements.get(module.entitlement))
        choice = choices.get(module.key)
        if not isinstance(choice, bool):
            choice = None
        wanted = choice
        if wanted is None:
            wanted = _default_on(module, entitlements)
        on = allowed and wanted and all(states[key].on for key in module.requires)
        states[module.key] = State(module, allowed, choice, on)
    return states


def choices_of(organisation):
    """The owner's choices. Till shifts have had their own column since step 4.1, which
    stays the only place that choice is kept."""
    choices = dict(organisation.modules or {})
    choices["shifts"] = organisation.use_shifts
    return choices


def states(organisation=None):
    """The modules of the business in context."""
    organisation = organisation or orgs.primary_organisation()
    return resolve(choices_of(organisation), subscriptions.entitlements())


def is_on(key, organisation=None):
    return states(organisation)[key].on


def hidden_permissions(organisation=None):
    """The permission codes of the modules that are turned off."""
    return {
        code
        for state in states(organisation).values()
        if state.turned_off
        for code in state.module.permissions
    }


def turned_off_keys(organisation=None):
    """For screens a permission alone cannot hide, such as the Transfers tab."""
    return [key for key, state in states(organisation).items() if state.turned_off]


def turned_off_module(permission_code):
    """The name of the turned-off module `permission_code` belongs to, else None. Most
    codes belong to no module and cost no query."""
    module = PERMISSION_MODULE.get(permission_code)
    if module is None or not states()[module.key].turned_off:
        return None
    return module.name


# ---------------------------------------------------------------- turning off and on (M.2)

_blockers = {}


def register_blocker(key, provider):
    """`provider()` returns the sentences that say why module `key` cannot be turned off now,
    for the business in context. Higher modules register theirs at start-up, as with `me`
    sections: this one cannot ask them."""
    _blockers[key] = provider


def blockers(key, organisation=None):
    """Why `key` cannot be turned off now; empty if it can."""
    return _reasons(key, states(organisation), {})


def _reasons(key, before, changes):
    """A module that needs this one must be off already, or go off in the same change."""
    needing = [
        f"Turn off \u201c{other.name}\u201d first."
        for other in MODULES
        if key in other.requires
        and before[other.key].on
        and changes.get(other.key, True) is not False
    ]
    provider = _blockers.get(key)
    return needing + (provider() if provider else [])


@transaction.atomic
def set_switches(organisation, changes, *, actor):
    """Apply the owner's choices, {key: True, False or None for the default}, all together or
    not at all. Turning a module off never deletes anything. The caller checks that `actor`
    may edit the business; the change is written to the audit log."""
    unknown = sorted(set(changes) - set(BY_KEY))
    if unknown:
        raise NotFoundError(f"There is no module called {unknown[0]}.", code="unknown_module")
    if any(choice is not None and not isinstance(choice, bool) for choice in changes.values()):
        raise DomainError("A switch is on, off or left at its default.", code="validation_error")
    organisation = Organisation.objects.select_for_update().get(pk=organisation.pk)
    entitlements = subscriptions.entitlements()
    before_choices = choices_of(organisation)
    after_choices = {**before_choices, **changes}
    before = resolve(before_choices, entitlements)
    after = resolve(after_choices, entitlements)

    for key, choice in changes.items():
        module = BY_KEY[key]
        if choice is True and not after[key].allowed:
            raise EntitlementExceeded(
                f"Your plan does not include \u201c{module.name}\u201d.",
                extra={"entitlement": module.entitlement, "limit": None},
            )
        if choice is True and not after[key].on:
            needed = next(BY_KEY[k] for k in module.requires if not after[k].on)
            raise ConflictError(f"Turn on \u201c{needed.name}\u201d first.", code="module_needs")
        if before[key].on and not after[key].on:
            reasons = _reasons(key, before, changes)
            if reasons:
                raise ConflictError(
                    " ".join(reasons),
                    code="module_in_use",
                    extra={"module": key, "reasons": reasons},
                )

    stored = dict(organisation.modules or {})
    for key, choice in changes.items():
        if key == "shifts":
            continue
        if choice is None:
            stored.pop(key, None)
        else:
            stored[key] = choice
    fields = {"modules": stored}
    if "shifts" in changes:
        fields["use_shifts"] = changes["shifts"]
    if any(getattr(organisation, name) != value for name, value in fields.items()):
        orgs.update_organisation(organisation, actor=actor, **fields)
    return states(organisation)


# What each business type starts with switched off (doc 27 §5.4). Everything else starts on.
# A type never sets shifts, and changing it later flips nothing by itself.
BUSINESS_TYPE_OFF = {
    "shop": ("credit", "transfers", "pricing"),
    "supermarket": ("credit",),
    "wholesale": (),
    "pharmacy": ("credit", "pricing"),
    "takeaway": ("transfers", "labels", "pricing"),
    "services": ("purchasing", "transfers", "labels", "pricing"),
    "other": (),
}


# Modules that are off by default but that a type starts with (doc 30 §4.1).
BUSINESS_TYPE_ON = {"pharmacy": ("batches",)}


def starting_switches(business_type):
    """The `modules` value a new business of this type starts with; blank gives all on."""
    return {
        **{key: False for key in BUSINESS_TYPE_OFF.get(business_type, ())},
        **{key: True for key in BUSINESS_TYPE_ON.get(business_type, ())},
    }


def business_types():
    """The types offered at sign-up and in Settings, with what each starts without."""
    return [
        {"value": value, "label": label, "starts_off": list(BUSINESS_TYPE_OFF[value])}
        for value, label in Organisation.BusinessType.choices
    ]


def describe(organisation=None):
    """What the Features card shows (doc 27 §5.5): each module, whether it is on, and what
    stops it being changed."""
    organisation = organisation or orgs.primary_organisation()
    entitlements = subscriptions.entitlements()
    found = resolve(choices_of(organisation), entitlements)
    rows = []
    for key, state in found.items():
        module = state.module
        rows.append(
            {
                "key": key,
                "name": module.name,
                "description": module.description,
                "on": state.on,
                "allowed": state.allowed,
                "choice": state.choice,
                "default_on": _default_on(module, entitlements),
                "plan_needed": None
                if state.allowed
                else subscriptions.first_plan_with(module.entitlement),
                "turn_on_first": [BY_KEY[k].name for k in module.requires if not found[k].on],
                "blockers": _reasons(key, found, {}) if state.on else [],
            }
        )
    return rows
