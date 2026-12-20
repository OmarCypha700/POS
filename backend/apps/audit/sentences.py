# ruff: noqa: E501  (sentence templates read better on one line)
"""Every audit action in a plain sentence, with its before and after values (step 5.3,
doc 19 §5.5).

Each action code has an area (for the filter) and a template. A template is a sentence with
placeholders, or a function of the event that returns one:

- `{actor}` the person who did it ("The system" when nobody did), `{target}` the record's
  name, `{reason}` the reason given;
- `{a.x}` / `{b.x}` a value from the event's after / before (dotted paths go deeper);
- `{kind:path}` formats the value: `money`, `qty`, `pct`, `words` (snake_case to words),
  `method`, or looks an id up by kind (`person`, `branch`, `register`, `variant`,
  `supplier`, `device`), or `scope` (who a role was given for).
- `[ ... ]` is left out when a value inside it is empty.

`tests/test_audit_viewer.py` fails when a code recorded anywhere has no template here."""

import re
from decimal import Decimal, InvalidOperation

from . import names as names_registry

AREAS = {
    "sales": "Sales and refunds",
    "cash": "Shifts, cash and expenses",
    "customers": "Customers",
    "products": "Products and prices",
    "stock": "Stock",
    "purchasing": "Suppliers and purchasing",
    "approvals": "Approvals",
    "staff": "Staff and roles",
    "business": "Business, branches and tills",
    "security": "Sign-in, devices and data",
    "payments": "Payments through a provider",
    "fees": "Payment fees",
}


def _password(ev):
    if (ev.after or {}).get("by_self"):
        return "{actor} changed their own password"
    return "{actor} changed the password of {target}[; {a.sessions_ended} sessions were signed out]"


def _wrong_password(ev):
    if ((ev.after or {}).get("in_a_row") or 0) > 1:
        return "Someone typed a wrong password for {target}'s account ({a.in_a_row} in a row)"
    return "Someone typed a wrong password for {target}'s account"


def _two_step_reset(ev):
    if (ev.after or {}).get("on_server"):
        return "Two-step sign-in for {target} was turned off on the server PC"
    return "{actor} turned off two-step sign-in for {target} (they set it up again)"


def _two_step_requirement(ev):
    if not (ev.after or {}).get("permissions"):
        return "{actor} stopped requiring two-step sign-in"
    return "{actor} changed who must use two-step sign-in"


def _payment_account_changed(ev):
    if (ev.after or {}).get("keys_replaced"):
        return "{actor} entered new keys for the payment account {a.display_name}"
    return "{actor} changed the payment account {a.display_name} ({words:a.status})"


def _price(ev):
    if (ev.after or {}).get("variant"):
        return "{actor} changed the price of {variant:a.variant} from {money:b.price} to {money:a.price}"
    return "{actor} changed the price of {target} from {money:b.price} to {money:a.price}"


def _cost(ev):
    source = str((ev.after or {}).get("source", ""))
    how = " when goods were received" if source.startswith("goods_receipt") else ""
    return (
        "The cost of {variant:a.variant} changed from {money:b.cost_price} to {money:a.cost_price}"
        + how
    )


def _sale(ev):
    discount = (ev.after or {}).get("discount_total")
    extra = " with a discount of {money:a.discount_total}" if _nonzero(discount) else ""
    return "{actor} recorded sale {a.receipt_no} for {money:a.total}" + extra


def _decision(word):
    return (
        "{actor} " + word + " {person:a.requested_by}'s request for {words:a.action}"
        "[ of {money:a.amount}][ ({channel:a.channel})][: {reason}]"
    )


ACTIONS = {
    # Sales and refunds
    "sale.recorded": ("sales", _sale),
    "sale.voided": (
        "sales",
        "{actor} voided sale {target} and gave back {money:a.refund_total}[: {reason}]",
    ),
    "sale.returned": (
        "sales",
        "{actor} took a return on sale {target} and refunded {money:a.refund_total}"
        "[ (refund receipt {a.receipt_no})][: {reason}]",
    ),
    "conflict.resolved": (
        "sales",
        "{actor} resolved a problem from a till ({words:a.type})[: {a.note}]",
    ),
    "conflict.dismissed": (
        "sales",
        "{actor} dismissed a problem from a till ({words:a.type})[: {a.note}]",
    ),
    # Shifts, cash and expenses
    "shift.opened": (
        "cash",
        "{actor} opened a shift on {target} with a float of {money:a.opening_float}",
    ),
    "shift.closed": (
        "cash",
        "{actor} closed the shift on {target}: counted {money:a.counted_cash}, "
        "expected {money:a.expected_cash}, difference {money:a.difference}",
    ),
    "cash.movement_recorded": (
        "cash",
        "{actor} recorded a cash {words:a.kind} of {money:a.amount} on {target}[: {a.reason}]",
    ),
    "drawer.opened": (
        "cash",
        "{actor} opened the cash drawer at {target} ({words:a.reason})[: {a.note}]",
    ),
    "expense.recorded": (
        "cash",
        "{actor} recorded an expense of {money:a.amount}[ for {a.category}][ by {method:a.method}][: {a.note}]",
    ),
    "expense_category.created": ("cash", "{actor} added the expense category {a.name}"),
    "expense_category.updated": ("cash", "{actor} changed the expense category {target}"),
    # Customers
    "customer.created": ("customers", "{actor} added the customer {a.name}"),
    "customer.updated": ("customers", "{actor} changed the customer {target}"),
    "customer.payment_recorded": (
        "customers",
        "{actor} recorded a payment of {money:a.amount} from {target}[ by {method:a.method}]"
        "[ (receipt {a.receipt_no})][; they now owe {money:a.balance_after}]",
    ),
    # Products and prices
    "category.created": ("products", "{actor} added the category {a.name}"),
    "category.updated": ("products", "{actor} changed the category {target}"),
    "product.created": ("products", "{actor} added the product {a.name}[ at {money:a.price}]"),
    "product.updated": ("products", "{actor} changed the product {target}"),
    "variant.created": (
        "products",
        "{actor} added the size {a.name} to {target}[ at {money:a.price}]",
    ),
    "variant.reordered": ("products", "{actor} reordered the variants of {target}"),
    "variant.updated": ("products", "{actor} changed {variant:a.variant}"),
    "price.changed": ("products", _price),
    # Labels and in-store barcodes (step 7.1, doc 22 §5.2–5.4)
    "product.barcodes_given": (
        "products",
        "{actor} gave {a.count} products in-store barcodes ({a.first} to {a.last})",
    ),
    "labels.template_created": ("products", "{actor} made the label template {a.name}"),
    "labels.template_changed": (
        "products",
        "{actor} changed the label template {a.name}[ (now version {a.version})]",
    ),
    "labels.printed": (
        "products",
        "{actor} printed {a.labels} labels for {a.products} products (print job {a.number}, {a.template})",
    ),
    "labels.marked_done": (
        "products",
        "{actor} marked {a.count} out-of-date labels as done without reprinting[: {reason}]",
    ),
    "product.cost_updated": ("products", _cost),
    # Stock
    "stock.adjusted": (
        "stock",
        "{actor} changed the stock of {target} from {qty:b.on_hand} to {qty:a.on_hand}[ ({words:a.reason})]",
    ),
    "stock.opening_set": ("stock", "{actor} set the opening stock of {target} to {qty:a.on_hand}"),
    "stock.batches_counted": (
        "stock",
        "{actor} counted {qty:a.quantity} of {target} into batches[ ({a.batches})]",
    ),
    "stock_transfer.sent": ("stock", "{actor} sent transfer {a.number} to {branch:a.to_branch}"),
    "stock_transfer.received": ("stock", "{actor} received transfer {target}[: {reason}]"),
    "stock_transfer.cancelled": ("stock", "{actor} cancelled transfer {target}[: {reason}]"),
    "stocktake.started": (
        "stock",
        "{actor} started stocktake {a.number}[ ({items:a.lines} to count)]",
    ),
    "stocktake.submitted": (
        "stock",
        "{actor} finished counting stocktake {target}: {items:a.lines_counted} counted, "
        "{a.lines_different} different from the records, worth {money:a.difference_value}",
    ),
    "stocktake.applied": (
        "stock",
        "{actor} applied stocktake {target}, correcting {items:a.lines_different} worth {money:a.difference_value}",
    ),
    "stocktake.reopened": (
        "stock",
        "{actor} reopened stocktake {target} for recounting[: {reason}]",
    ),
    "stocktake.cancelled": ("stock", "{actor} cancelled stocktake {target}[: {reason}]"),
    # Suppliers and purchasing
    "supplier.created": ("purchasing", "{actor} added the supplier {a.name}"),
    "supplier.updated": ("purchasing", "{actor} changed the supplier {target}"),
    "supplier.payment_recorded": (
        "purchasing",
        "{actor} recorded a payment of {money:a.amount} to {target}[ by {method:a.method}]"
        "[ (reference {a.reference})][; still owed {money:a.balance}]",
    ),
    "purchase_order.created": (
        "purchasing",
        "{actor} drafted purchase order {target}[ for {supplier:a.supplier}]",
    ),
    "purchase_order.updated": ("purchasing", "{actor} changed purchase order {target}"),
    "purchase_order.ordered": ("purchasing", "{actor} placed purchase order {target}"),
    "purchase_order.partly_received": ("purchasing", "Purchase order {target} was partly received"),
    "purchase_order.received": ("purchasing", "Purchase order {target} was fully received"),
    "purchase_order.closed": (
        "purchasing",
        "{actor} closed purchase order {target}; the rest is no longer expected[: {reason}]",
    ),
    "purchase_order.cancelled": (
        "purchasing",
        "{actor} cancelled purchase order {target}[: {reason}]",
    ),
    "goods.received": (
        "purchasing",
        "{actor} received goods {a.number}[ from {supplier:a.supplier}] worth {money:a.total}[ (invoice {a.invoice})]",
    ),
    # Approvals
    "approval.requested": (
        "approvals",
        "{actor} asked for approval: {a.summary}[ ({money:a.amount})][: {reason}]",
    ),
    "approval.approved": ("approvals", _decision("approved")),
    "approval.declined": ("approvals", _decision("declined")),
    "approval.cancelled": ("approvals", "The request “{target}” was cancelled[ by {actor_named}]"),
    "approval.used": ("approvals", "An approval was used on {target}"),
    "approval_policy.updated": ("approvals", "{actor} changed the approval rule for {target}"),
    "approval_key.created": (
        "approvals",
        "{actor} set up {target} to approve without internet[ until {date:a.expires_at}]",
    ),
    "approval_key.revoked": (
        "approvals",
        "{actor} removed {target}'s offline approval[ ({words:a.reason})]",
    ),
    "manager_pin.set": ("approvals", "{actor} set an approval PIN"),
    "manager_pin.changed": ("approvals", "{actor} changed their approval PIN"),
    "manager_pin.locked": ("approvals", "{target}'s approval PIN was locked after wrong tries"),
    # Staff and roles
    "membership.created": ("staff", "{actor} added {target} to the staff"),
    "membership.updated": (
        "staff",
        "{actor} changed {target}'s access from {words:b.status} to {words:a.status}",
    ),
    "role.assigned": ("staff", "{actor} gave {target} the role {a.role_name}[ ({scope:a})]"),
    "role.unassigned": ("staff", "{actor} took the role {b.role_name} from {target}[ ({scope:b})]"),
    "role.created": ("staff", "{actor} made the role {a.name}[ as a copy of {a.copied_from}]"),
    "role.updated": ("staff", "{actor} changed the role {target}"),
    "role.deleted": ("staff", "{actor} deleted the role {b.name}"),
    "role.limit_changed": (
        "staff",
        "{actor} changed the discount limit of {target} from {pct:b.conditions.max_percent} "
        "to {pct:a.conditions.max_percent}",
    ),
    "role.template_updated": ("staff", "New permissions were added to the built-in role {target}"),
    "user.password_changed": ("staff", _password),
    # Business, branches and tills
    "tenant.created": ("business", "The business {a.name} was created"),
    "organisation.created": ("business", "{actor} set up the business details"),
    "organisation.updated": ("business", "{actor} changed the business details"),
    "display.logo_changed": ("business", "{actor} changed the shop logo"),
    "display.slide_added": ("business", "{actor} added a promotion to the customer screen"),
    "display.slide_changed": ("business", "{actor} changed a promotion on the customer screen"),
    "display.slide_removed": ("business", "{actor} removed a promotion from the customer screen"),
    "branch.created": ("business", "{actor} added the branch {a.name}"),
    "branch.updated": ("business", "{actor} changed the branch {target}"),
    "register.created": ("business", "{actor} added the till {a.name}"),
    "register.updated": ("business", "{actor} changed the till {target}"),
    # Sign-in, devices and data
    "device.registered": (
        "security",
        "{actor} set up a device ({target})[ as {register:a.register_id}]",
    ),
    "device.register_assigned": (
        "security",
        "{actor} set a device ({target}) to work as {register:a.register_id}",
    ),
    "device.revoked": ("security", "{actor} blocked a device ({target}) from the business"),
    "auth.refresh_reuse_detected": (
        "security",
        "A sign-in on {target} was used twice, so that sign-in was ended (it may have been copied)",
    ),
    "data.exported": ("security", "{actor} downloaded all the business's data"),
    # Moving a business (step 9.2)
    "business.frozen": (
        "security",
        "The business was made read-only, to be moved to another server",
    ),
    "business.moved": (
        "security",
        "The business moved to another server, and its tills are now sent there",
    ),
    "business.unfrozen": ("security", "The move was abandoned and the business opened again"),
    "business.held_applied": (
        "security",
        "Sales the tills sent during the move were added",
    ),
    "subscription.plan_changed": (
        "security",
        "The plan was changed by Alfa Calix at the business's request",
    ),
    "business.arrived": (
        "security",
        "The business was moved here, and {target} was given a first password",
    ),
    "business.first_password_replaced": ("security", "{target} was given a new first password"),
    # Sign-in security (step 5.6)
    "auth.signed_in": ("security", "{actor} signed in"),
    "auth.sign_in_failed": ("security", _wrong_password),
    "auth.paused": (
        "security",
        "{target}'s account was paused for {a.minutes} minutes after {a.wrong_passwords} wrong passwords in a row",
    ),
    "auth.pause_lifted": (
        "security",
        "{actor} let {target} sign in again before the pause after wrong passwords ended",
    ),
    # Two-step sign-in (step 5.5)
    "two_step.enabled": ("security", "{actor} turned on two-step sign-in"),
    "two_step.disabled": ("security", "{actor} turned off their two-step sign-in"),
    "two_step.reset": ("security", _two_step_reset),
    "two_step.recovery_codes_renewed": (
        "security",
        "{actor} made new recovery codes for two-step sign-in (the old ones stopped working)",
    ),
    "two_step.recovery_code_used": (
        "security",
        "{actor} signed in with a recovery code instead of the authenticator app",
    ),
    "two_step.requirement_changed": ("security", _two_step_requirement),
    # Payments through a provider (step 6.1, doc 21 §5.8)
    "payments.account_connected": (
        "payments",
        "{actor} connected the payment account {a.display_name} ({a.provider}, {a.mode} mode)",
    ),
    "payments.account_changed": ("payments", _payment_account_changed),
    "payments.account_checked": (
        "payments",
        "{actor} checked the payment account's keys with the provider",
    ),
    "payments.requested": (
        "payments",
        "{actor} asked a customer ({a.customer_phone}) to pay {money:a.amount} by {method:a.channel} through the provider",
    ),
    "payments.succeeded": (
        "payments",
        "The provider confirmed a payment of {money:a.amount} (reference {a.reference})",
    ),
    "payments.failed": (
        "payments",
        "A payment of {money:a.amount} through the provider did not go through[: {reason}]",
    ),
    "payments.cancelled": (
        "payments",
        "{actor} stopped waiting for a payment of {money:a.amount} through the provider",
    ),
    "payments.mismatch": (
        "payments",
        "The provider confirmed a different amount for a payment of {money:a.amount}; it is not counted as paid[: {reason}]",
    ),
    "payments.attached": (
        "payments",
        "{actor} attached a payment of {money:a.amount} through the provider to sale {a.receipt_no}[: {reason}]",
    ),
    "payments.settlements_fetched": (
        "payments",
        "{actor} fetched the provider's settlements from {date:a.from} to {date:a.to}: {a.new} new, {a.changed} changed",
    ),
    "payments.settlement_changed": (
        "payments",
        "The provider changed a settlement it had reported (now {money:a.net_amount} paid out)[: {reason}]",
    ),
    "payments.used": (
        "payments",
        "A sale ({a.receipt_no}) used a payment of {money:a.amount} the provider confirmed",
    ),
    "payments.expired": (
        "payments",
        "A payment of {money:a.amount} got no answer from the provider within 24 hours",
    ),
    # Refunds through the provider (step 6.4, doc 21 §5.4)
    "payments.refund_requested": (
        "payments",
        "{actor} asked for a refund of {money:a.amount} through the provider (payment {a.payment_reference})[: {reason}]",
    ),
    "payments.refund_approved": (
        "payments",
        "{actor} approved a refund of {money:a.amount} through the provider",
    ),
    "payments.refund_sent": (
        "payments",
        "The provider accepted a refund of {money:a.amount} (reference {a.reference})",
    ),
    "payments.refund_needs_attention": (
        "payments",
        "The provider needs the customer's bank account for a refund of {money:a.amount}",
    ),
    "payments.refunded": (
        "payments",
        "The provider refunded {money:a.amount} to the customer (reference {a.reference})",
    ),
    "payments.refund_failed": (
        "payments",
        "A refund of {money:a.amount} through the provider failed[: {reason}]",
    ),
    "payments.refund_cancelled": (
        "payments",
        "{actor} closed a refund of {money:a.amount} that was not sent through the provider[: {reason}]",
    ),
    # Payment fee schedules (step 6.6, doc 21 §5.6)
    "pricing.fee_schedule_created": (
        "fees",
        "{actor} entered the fees for {method:a.method}[ through {a.provider}]: {a.rate_percent} % plus {money:a.fixed}, from {date:a.effective_from} (checked {date:a.checked_on})",
    ),
    "pricing.fee_schedule_changed": (
        "fees",
        "{actor} changed the end date or note of the fees for {method:a.method}[ through {a.provider}]",
    ),
    # Pricing assistant (step 6.7, doc 21 §5.7)
    "pricing.run_created": (
        "products",
        "{actor} ran the pricing assistant (run {a.number}): {a.changes} new prices suggested, {a.same} unchanged, {a.left_out} left out",
    ),
    "pricing.run_asked": (
        "products",
        "{actor} asked for approval of {a.changes} prices from pricing run {a.number}[: {reason}]",
    ),
    "pricing.run_applied": (
        "products",
        "{actor} applied pricing run {a.number}: {a.applied} new prices[, {a.left_as_they_are} left as they were because they changed since the run]",
    ),
    "pricing.run_declined": (
        "products",
        "{actor} declined the prices from pricing run {a.number}[: {reason}]",
    ),
    "pricing.run_withdrawn": (
        "products",
        "{actor} took back the request for pricing run {a.number}",
    ),
    "audit.exported": (
        "security",
        "{actor} downloaded the audit log from {date:a.from} to {date:a.to}[ (entries {a.first_seq} to {a.last_seq})]",
    ),
}

ACTION_LABELS = {
    "sales.refund": "a refund",
    "sales.void": "a void",
    "sales.discount": "a discount",
    "inventory.stocktake": "a stocktake",
    "pricing.price_change": "price changes from the pricing assistant",
}
CHANNELS = {
    "remote": "from their own device",
    "same_till_pin": "with their PIN on the till",
    "offline_signed": "with their PIN on the till, without internet",
}
METHODS = {"momo": "mobile money", "card": "card", "cash": "cash", "bank": "bank transfer"}
NAME_KINDS = {"person", "branch", "register", "variant", "supplier", "device"}

_PLACEHOLDER = re.compile(r"\{(?:(\w+):)?([\w.]+)\}")
_OPTIONAL = re.compile(r"\[([^\[\]]*)\]")


def _nonzero(value):
    try:
        return value is not None and Decimal(str(value)) != 0
    except InvalidOperation:
        return False


def template_for(event):
    entry = ACTIONS.get(event.action)
    if entry is None:
        return None
    template = entry[1]
    return template(event) if callable(template) else template


def _path(event, path):
    head, *rest = path.split(".")
    value = {"a": event.after, "b": event.before}.get(head)
    for key in rest:
        value = value.get(key) if isinstance(value, dict) else None
    return value


# ---------------------------------------------------------------- names


def wanted_names(events):
    """Every id the page's sentences, actors, branches and devices need named."""
    wanted = {}

    def want(kind, value):
        if value:
            wanted.setdefault(kind, set()).add(str(value))

    for ev in events:
        want("person", ev.actor_membership_id)
        want("branch", ev.branch_id)
        want("device", ev.device_id)
        if ev.target_id:
            want(f"target:{ev.target_type}", ev.target_id)
        template = template_for(ev) or ""
        for kind, path in _PLACEHOLDER.findall(template):
            if kind in NAME_KINDS:
                want(kind, _path(ev, path))
            elif kind == "scope":
                scope = _path(ev, path) or {}
                scope_kind = {"branch": "branch", "register": "register"}.get(
                    scope.get("scope_type")
                )
                for scope_id in scope.get("scope_ids") or []:
                    if scope_kind:
                        want(scope_kind, scope_id)
        for field, kind in FIELD_KINDS.items():
            for side in (ev.before, ev.after):
                if isinstance(side, dict):
                    want(kind, side.get(field))
        for side in (ev.before, ev.after):
            if isinstance(side, dict) and isinstance(side.get("permissions"), list):
                for code in side["permissions"]:
                    want("permission", code)
    return wanted


class Names:
    def __init__(self, events):
        events = list(events)
        self.found = names_registry.resolve(wanted_names(events)) if events else {}
        self.context = names_registry.context() if events else {}

    def get(self, kind, value):
        if not value:
            return None
        return self.found.get(kind, {}).get(str(value))

    def target(self, event):
        return self.get(f"target:{event.target_type}", event.target_id)


# ---------------------------------------------------------------- formatting


def _money(value, names):
    try:
        amount = Decimal(str(value)).quantize(Decimal("0.01"))
    except InvalidOperation:
        return str(value)
    currency = names.context.get("currency", "")
    return f"{currency} {amount:,.2f}".strip()


def _qty(value):
    try:
        number = Decimal(str(value))
    except InvalidOperation:
        return str(value)
    text = f"{number:f}"
    return text.rstrip("0").rstrip(".") if "." in text else text


def _scope(scope, names):
    kind = scope.get("scope_type")
    if kind == "business":
        return "whole business"
    labels = [names.get(kind, i) or "a removed " + kind for i in scope.get("scope_ids") or []]
    return ", ".join(labels) if labels else None


def _format(kind, value, event, names):
    if value is None or value == "" or value == []:
        return None
    if kind == "money":
        return _money(value, names)
    if kind == "qty":
        return _qty(value)
    if kind == "pct":
        return f"{_qty(value)}%"
    if kind == "words":
        return ACTION_LABELS.get(str(value), str(value).replace("_", " "))
    if kind == "channel":
        return CHANNELS.get(str(value), str(value).replace("_", " "))
    if kind == "items":
        count = _qty(value)
        return f"{count} item" if count == "1" else f"{count} items"
    if kind == "method":
        return METHODS.get(str(value), str(value).replace("_", " "))
    if kind == "date":
        return str(value)[:10]
    if kind == "scope":
        return _scope(value, names) if isinstance(value, dict) else None
    if kind in NAME_KINDS:
        return names.get(kind, value) or _unknown(kind)
    return str(value)


def _unknown(kind):
    return {"person": "someone", "variant": "a product"}.get(kind, f"a {kind}")


def _value(kind, path, event, names):
    if path == "actor":
        return names.get("person", event.actor_membership_id) or (
            "Someone" if event.actor_membership_id else "The system"
        )
    if path == "actor_named":
        return names.get("person", event.actor_membership_id)
    if path == "target":
        return names.target(event) or _unknown_target(event)
    if path == "reason":
        return event.reason or None
    value = _path(event, path)
    if kind == "pct" and value is None and path.endswith("max_percent"):
        return "no limit"
    return _format(kind, value, event, names)


def _unknown_target(event):
    return event.target_type.replace("_", " ") if event.target_type else "a record"


def sentence(event, names):
    template = template_for(event)
    if template is None:
        return f"{event.action} ({event.target_type})"

    def fill(text, optional):
        empty = False

        def one(match):
            nonlocal empty
            value = _value(match.group(1), match.group(2), event, names)
            if value is None:
                empty = True
                return ""
            return value

        filled = _PLACEHOLDER.sub(one, text)
        return "" if (optional and empty) else filled

    text = _OPTIONAL.sub(lambda m: fill(m.group(1), True), template)
    text = fill(text, False)
    return text[0].upper() + text[1:] + "." if text else text


# ---------------------------------------------------------------- before and after

# The names of organisations/modules.py, which this module is too low to import (a test keeps
# the two the same).
BUSINESS_TYPE_NAMES = {
    "shop": "Shop or mini-mart",
    "supermarket": "Supermarket",
    "wholesale": "Wholesale",
    "pharmacy": "Pharmacy or chemical shop",
    "takeaway": "Food takeaway",
    "services": "Salon or services",
    "other": "Other",
}
MODULE_NAMES = {
    "shifts": "Till shifts",
    "customers": "Customers",
    "credit": "Credit sales",
    "expenses": "Expenses",
    "purchasing": "Suppliers and purchasing",
    "transfers": "Stock transfers",
    "labels": "Price labels",
    "pricing": "Pricing assistant",
    "customer_display": "Customer screen",
    "batches": "Batches and expiry",
}
FIELD_LABELS = {
    "name": "Name",
    "enabled": "Two-step sign-in on",
    "description": "Description",
    "is_active": "In use",
    "status": "Status",
    "threshold_amount": "Needs approval above",
    "threshold_percent": "Or when more than this % of items differ",
    "grace_minutes": "Own-sale void allowed within (minutes)",
    "allow_offline": "May be approved without internet",
    "pending_minutes": "A request waits (minutes)",
    "approved_minutes": "An approval can be used for (minutes)",
    "register_id": "Till",
    "branch_id": "Branch",
    "category_id": "Category",
    "cost_price": "Cost",
    "price": "Price",
    "sku": "SKU",
    "barcodes": "Barcodes",
    "legal_name": "Legal name",
    "trading_name": "Trading name",
    "tin": "TIN",
    "vat_registered": "VAT registered",
    "receipt_footer": "Receipt footer",
    "use_shifts": "Use shifts",
    "require_shift_for_cash": "Cash sales need an open shift",
    "business_type": "Business type",
    "modules": "Features",
    "credit_limit": "Credit limit",
    "on_hand": "On hand",
    "role_name": "Role",
    "copied_from": "Copied from",
    "track_stock": "Track stock",
    "track_batches": "Track batches",
    "unit": "Unit",
    "sort_order": "Order",
    "code": "Code",
    "outlet_id": "Outlet",
}
FIELD_KINDS = {
    "register_id": "register",
    "branch_id": "branch",
    "branch": "branch",
    "to_branch": "branch",
    "category_id": "category",
    "supplier": "supplier",
}
MONEY_FIELDS = {
    "threshold_amount",
    "amount",
    "total",
    "price",
    "cost_price",
    "opening_float",
    "counted_cash",
    "expected_cash",
    "difference",
    "difference_value",
    "refund_total",
    "discount_total",
    "balance",
    "balance_after",
    "credit_limit",
}
WORD_FIELDS = {"status", "kind", "action", "method", "type", "scope_type", "channel", "reason"}
# Ids and internals that say nothing to a reader; the sentence covers what matters.
HIDDEN = {
    "variant",
    "movement_id",
    "reversal_id",
    "payment_id",
    "price_version_id",
    "approval_ids",
    "requested",
    "requested_by",
    "requested_by_id",
    "sent_by_membership_id",
    "user_id",
    "installation_id",
    "membership",
    "added_by",
    "device",
    "role_id",
    "scope_ids",
    "source",
    "migration_id",
    "issues",
    "conditions",
    "lines",
    "short",
    "before",
    "after",
    "target_id",
    "sha256",
    "last_hash",
    "purchase_order",
    "currency",
    "deployment_mode",
    "on_server",
    "in_a_row",
    "wrong_passwords",
    "minutes",
    "paused_until",
}
NULL_TEXT = {
    "pending_minutes": "the usual time",
    "approved_minutes": "the usual time",
    "business_type": "not set",
}


def _show(field, value, names):
    if value is None or value == "":
        return NULL_TEXT.get(field, "empty")
    if isinstance(value, bool):
        return "yes" if value else "no"
    if field in FIELD_KINDS:
        return names.get(FIELD_KINDS[field], value) or "a removed record"
    if field in MONEY_FIELDS and not isinstance(value, (list, dict)):
        return _money(value, names)
    if field == "business_type":
        return BUSINESS_TYPE_NAMES.get(value, value)
    if field == "refunds" and isinstance(value, dict):
        return ", ".join(f"{METHODS.get(k, k)} {_money(v, names)}" for k, v in value.items())
    if field in WORD_FIELDS and isinstance(value, str):
        if field == "method":
            return METHODS.get(value, value.replace("_", " "))
        return ACTION_LABELS.get(value, CHANNELS.get(value, value.replace("_", " ")))
    if isinstance(value, list):
        if any(isinstance(v, dict) for v in value):
            return f"{len(value)} lines"
        return ", ".join(str(v) for v in value) or "none"
    if field == "modules" and isinstance(value, dict):
        chosen = [f"{MODULE_NAMES.get(k, k)} {'on' if v else 'off'}" for k, v in value.items()]
        return ", ".join(chosen) or "the defaults"
    if isinstance(value, dict):
        return ", ".join(f"{k}: {v}" for k, v in value.items())
    return str(value)


def _label(field):
    return FIELD_LABELS.get(field, field.replace("_", " ").capitalize())


def changes(event, names):
    """What changed, as rows {field, label, before, after} in words. For a new record only
    `after` is filled in; for a deleted one only `before`."""
    before = event.before if isinstance(event.before, dict) else None
    after = event.after if isinstance(event.after, dict) else None
    if before is None and after is None:
        return []
    rows = []
    for field in list(dict.fromkeys([*(before or {}), *(after or {})])):
        if field in HIDDEN:
            continue
        old = before.get(field) if before is not None else None
        new = after.get(field) if after is not None else None
        if field == "permissions":
            rows.extend(_permission_rows(before, after, names))
            continue
        if before is not None and after is not None and old == new:
            continue
        if (
            before is None
            and (new in (None, "", [], False) or (field == "modules" and not new))
            or after is None
            and old in (None, "", [])
        ):
            continue
        rows.append(
            {
                "field": field,
                "label": _label(field),
                "before": _show(field, old, names) if before is not None else None,
                "after": _show(field, new, names) if after is not None else None,
            }
        )
    return rows


def _permission_rows(before, after, names):
    old = set((before or {}).get("permissions") or [])
    new = set((after or {}).get("permissions") or [])
    rows = []
    for label, codes in (("Permission added", new - old), ("Permission removed", old - new)):
        for code in sorted(codes):
            text = names.get("permission", code) or code
            rows.append({"field": "permissions", "label": label, "before": None, "after": text})
    return rows


def area_of(action):
    entry = ACTIONS.get(action)
    return entry[0] if entry else None
