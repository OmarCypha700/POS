from django.apps import AppConfig
from django.db.models.signals import post_migrate


class PlatformCoreConfig(AppConfig):
    name = "apps.platform_core"
    label = "platform_core"

    def ready(self):
        from .rls import apply_after_migrate

        # Row-level security on every tenant table after each migrate (step 8.2). Sent once
        # per app; the receiver is idempotent and adds only what is missing.
        post_migrate.connect(apply_after_migrate, dispatch_uid="acpos_rls_policies")
