from django.apps import AppConfig


class ApprovalsConfig(AppConfig):
    name = "apps.approvals"
    label = "approvals"

    def ready(self):
        from apps.platform_core.me import register_section

        from .services import till_offline_keys, till_rules

        register_section("approval_rules", till_rules)
        register_section("offline_approvers", till_offline_keys)
