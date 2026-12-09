from django.apps import AppConfig
from django.db.models.signals import post_migrate


def _seed(sender, **kwargs):
    from .services import seed_plans

    seed_plans()


class SubscriptionsConfig(AppConfig):
    name = "apps.subscriptions"
    label = "subscriptions"

    def ready(self):
        from apps.platform_core.me import register_section

        from .licence import me_section

        post_migrate.connect(_seed, sender=self)
        # Step 8.4: the licence state, for the owner's and managers' notice. Null where
        # licences don't apply.
        register_section("licence", me_section)
