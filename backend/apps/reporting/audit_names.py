"""Gives the audit log the names of the records it mentions (step 5.3). The audit app sits
below the apps that own those records, so each app offers `selectors.audit_names()` and this
module, above them all, hands them to the audit app's registry at start-up."""

from apps.access_control import selectors as access_control
from apps.accounts import selectors as accounts
from apps.approvals import selectors as approvals
from apps.audit import names
from apps.cash_management import selectors as cash_management
from apps.catalogue import selectors as catalogue
from apps.customers import selectors as customers
from apps.expenses import selectors as expenses
from apps.inventory import selectors as inventory
from apps.organisations import selectors as organisations
from apps.purchasing import selectors as purchasing
from apps.sales import selectors as sales

# Kinds a sentence names directly (`{branch:a.to_branch}`); every kind is also a target type.
DIRECT = {"person", "branch", "register", "variant", "supplier", "device", "permission", "category"}


def register_all():
    for module in (
        accounts,
        organisations,
        access_control,
        approvals,
        catalogue,
        inventory,
        sales,
        customers,
        expenses,
        cash_management,
        purchasing,
    ):
        for kind, resolver in module.audit_names().items():
            names.register(f"target:{kind}", resolver)
            if kind in DIRECT:
                names.register(kind, resolver)
    # A stock change is recorded against a variant; name it the same way.
    names.register("target:variant", catalogue.variant_names)
    names.register_context(organisations.business_currency)
