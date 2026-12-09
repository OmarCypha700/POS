from django.apps import AppConfig


class PaymentsConfig(AppConfig):
    name = "apps.payments"
    label = "payments"

    def ready(self):
        from apps.platform_core.me import register_section

        from .services import till_gateway

        # Step 6.3: whether the till may offer Request payment, cached with the rest of /me.
        register_section("payment_gateway", till_gateway)
