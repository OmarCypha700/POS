"""Why the Customers module cannot be turned off now (doc 27 §4.2)."""

from .models import Customer


def customers_blockers():
    reasons = []
    owing = Customer.objects.filter(balance__gt=0).count()
    if owing:
        reasons.append(f"{owing} customer{' still owes' if owing == 1 else 's still owe'} money.")
    held = Customer.objects.filter(balance__lt=0).count()
    if held:
        reasons.append(f"You still hold money for {held} customer{'' if held == 1 else 's'}.")
    return reasons
