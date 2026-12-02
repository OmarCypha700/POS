"""Tenant-scoped reads other modules may use."""

from .models import Branch, Register


def branch_ids_for_registers(register_ids):
    return set(Register.objects.filter(pk__in=register_ids).values_list("branch_id", flat=True))


def branch_exists(branch_id):
    return Branch.objects.filter(pk=branch_id).exists()


def get_register(register_id):
    return Register.objects.filter(pk=register_id).first()


def active_branch_count():
    return Branch.objects.filter(is_active=True).count()


def active_register_count():
    return Register.objects.filter(is_active=True).count()
