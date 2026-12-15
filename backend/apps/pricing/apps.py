from django.apps import AppConfig


class PricingConfig(AppConfig):
    name = "apps.pricing"
    label = "pricing"

    def ready(self):
        from apps.organisations.modules import register_blocker

        from .module_rules import pricing_blockers

        register_blocker("pricing", pricing_blockers)
