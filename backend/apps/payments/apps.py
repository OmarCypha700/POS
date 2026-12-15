from django.apps import AppConfig


class PaymentsConfig(AppConfig):
    name = "apps.payments"
    label = "payments"

    def ready(self):
        from apps.platform_core.me import register_section

        from .services import account_notice, till_gateway

        # Step 6.3: whether the till may offer Request payment, cached with the rest of /me.
        register_section("payment_gateway", till_gateway)
        # A recent change to the payment account, shown to owners until it is a week old.
        register_section("payment_account_notice", account_notice)
