from django.apps import AppConfig


class InventoryConfig(AppConfig):
    name = "apps.inventory"
    label = "inventory"

    def ready(self):
        from apps.organisations.modules import register_blocker

        from .module_rules import transfer_blockers

        register_blocker("transfers", transfer_blockers)
