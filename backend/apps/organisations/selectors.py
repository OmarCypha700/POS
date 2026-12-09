"""Tenant-scoped reads other modules may use."""

from .models import Branch, Register


def branch_ids_for_registers(register_ids):
    return set(Register.objects.filter(pk__in=register_ids).values_list("branch_id", flat=True))


def branch_exists(branch_id):
    return Branch.objects.filter(pk=branch_id).exists()


def get_register(register_id):
    return Register.objects.filter(pk=register_id).first()


def first_branch_id():
    """The oldest active branch, for records that belong to the whole business (step 6.7)."""
    return (
        Branch.objects.filter(is_active=True).order_by("created_at").values_list("id", flat=True)
    ).first()


def active_branch_ids():
    """Every active branch's id, oldest first (labels, step 7.1)."""
    return list(
        Branch.objects.filter(is_active=True).order_by("created_at").values_list("id", flat=True)
    )


def active_branch_count():
    return Branch.objects.filter(is_active=True).count()


def active_register_count():
    return Register.objects.filter(is_active=True).count()


def audit_names():
    """Name lookups for the audit log (step 5.3)."""
    from .models import Organisation, Tenant

    def named(model, field="name"):
        return lambda ids: dict(model.objects.filter(pk__in=ids).values_list("id", field))

    return {
        "branch": named(Branch),
        "register": named(Register),
        "organisation": named(Organisation, "legal_name"),
        "tenant": lambda ids: dict(Tenant.objects.filter(pk__in=ids).values_list("id", "name")),
    }


def business_currency():
    from .models import Organisation

    org = Organisation.objects.only("currency").first()
    return {"currency": org.currency} if org else {}


def two_step_for():
    """The permission codes that make someone "must use two-step sign-in" (step 5.5)."""
    from .models import Organisation

    org = Organisation.objects.only("two_step_for").order_by("created_at").first()
    return list(org.two_step_for or []) if org else []
