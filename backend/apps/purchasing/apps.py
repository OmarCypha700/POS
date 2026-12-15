from django.apps import AppConfig


class PurchasingConfig(AppConfig):
    name = "apps.purchasing"
    label = "purchasing"

    def ready(self):
        from apps.catalogue.services import register_uncount_blocker
        from apps.organisations.modules import register_blocker

        from .module_rules import orders_awaiting, purchasing_blockers

        register_blocker("purchasing", purchasing_blockers)
        register_uncount_blocker(orders_awaiting)
