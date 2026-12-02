"""Serializer fields that respect tenant scoping."""

from rest_framework import serializers


class ScopedPrimaryKeyRelatedField(serializers.PrimaryKeyRelatedField):
    """PK field whose queryset is the model's tenant-scoped manager, resolved per request.

    An id from another tenant therefore fails validation as "does not exist".
    """

    def __init__(self, model, **kwargs):
        self._model = model
        if not kwargs.get("read_only"):
            kwargs["queryset"] = model.all_tenants.none()  # placeholder; see get_queryset
        super().__init__(**kwargs)

    def get_queryset(self):
        return self._model.objects.all()
