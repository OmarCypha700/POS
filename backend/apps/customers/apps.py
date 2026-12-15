from django.apps import AppConfig


class CustomersConfig(AppConfig):
    name = "apps.customers"
    label = "customers"

    def ready(self):
        from apps.organisations.modules import register_blocker

        from .module_rules import customers_blockers

        register_blocker("customers", customers_blockers)
