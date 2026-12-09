from django.apps import AppConfig
from django.contrib.admin import apps as admin_apps


class StaffConfig(AppConfig):
    default = True
    name = "cc.staff"
    label = "staff"
    verbose_name = "Staff"


class ControlCentreAdminConfig(admin_apps.AdminConfig):
    """Django's admin with our site (sign-in with a code). Listed in INSTALLED_APPS in place
    of django.contrib.admin."""

    default = False
    default_site = "cc.staff.site.ControlCentreSite"
