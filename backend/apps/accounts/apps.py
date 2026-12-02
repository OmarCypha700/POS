from django.apps import AppConfig


class AccountsConfig(AppConfig):
    name = "apps.accounts"
    label = "accounts"

    def ready(self):
        from . import authentication  # noqa: F401  (registers the OpenAPI auth scheme)
