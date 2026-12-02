from django.apps import AppConfig


class MigrationConfig(AppConfig):
    """Migration packages: the owner's data export and moving a business between
    installations (doc 06 §10-12). Reads every module's records, so it is the top layer."""

    name = "apps.migration"
    label = "migration"
