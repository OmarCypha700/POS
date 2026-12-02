from rest_framework import mixins, serializers, viewsets

from apps.platform_core.policy import get_actor, scope_branch_ids

from ..models import AuditEvent


class AuditEventSerializer(serializers.ModelSerializer):
    class Meta:
        model = AuditEvent
        fields = [
            "id",
            "seq",
            "occurred_at",
            "action",
            "target_type",
            "target_id",
            "actor_membership_id",
            "device_id",
            "branch_id",
            "approval_request_id",
            "before",
            "after",
            "reason",
            "correlation_id",
            "hash",
        ]
        read_only_fields = fields


class AuditEventViewSet(mixins.ListModelMixin, mixins.RetrieveModelMixin, viewsets.GenericViewSet):
    serializer_class = AuditEventSerializer
    pagination_ordering = "-seq"
    isolation_model = AuditEvent
    required_permissions = {"list": "audit.event.view", "retrieve": "audit.event.view"}

    def get_queryset(self):
        if getattr(self, "swagger_fake_view", False):
            return AuditEvent.all_tenants.none()
        qs = AuditEvent.objects.all()
        branches = scope_branch_ids(get_actor(self.request), "audit.event.view")
        if branches is not None:
            qs = qs.filter(branch_id__in=branches)
        params = self.request.query_params
        for field in ("action", "target_type", "target_id"):
            if params.get(field):
                qs = qs.filter(**{field: params[field]})
        return qs
