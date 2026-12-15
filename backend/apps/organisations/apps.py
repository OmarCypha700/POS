from django.apps import AppConfig


class OrganisationsConfig(AppConfig):
    name = "apps.organisations"
    label = "organisations"

    def ready(self):
        from apps.platform_core.policy import register_module_gate

        from .modules import turned_off_module

        register_module_gate(turned_off_module)

        from apps.platform_core.me import register_section

        from .display import till_version

        # Step 29.3: the till fetches the customer screen's pictures only when this changes.
        register_section("display_version", till_version)
