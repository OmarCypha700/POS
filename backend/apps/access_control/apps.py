from django.apps import AppConfig
from django.db.models.signals import post_migrate


def _seed(sender, **kwargs):
    from .services import seed_permissions, seed_role_templates, sync_template_roles

    seed_permissions()
    seed_role_templates()
    sync_template_roles()


class AccessControlConfig(AppConfig):
    name = "apps.access_control"
    label = "access_control"

    def ready(self):
        from apps.platform_core.policy import register_evaluator

        from .evaluator import evaluator

        register_evaluator(evaluator)
        post_migrate.connect(_seed, sender=self)
