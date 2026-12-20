from django.apps import AppConfig


class InventoryConfig(AppConfig):
    name = "apps.inventory"
    label = "inventory"

    def ready(self):
        from apps.organisations.modules import register_blocker
        from apps.platform_core.me import register_section

        from .module_rules import transfer_blockers
        from .services import expiry_notice

        register_section("expiry_notice", expiry_notice)
        register_blocker("transfers", transfer_blockers)
