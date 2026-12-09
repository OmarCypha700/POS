from drf_spectacular.utils import extend_schema, inline_serializer
from rest_framework import serializers
from rest_framework.response import Response
from rest_framework.views import APIView

from .. import services


class SubscriptionView(APIView):
    """The tenant's plan and entitlements. Clients use this for UI gating only; the server
    enforces every limit itself."""

    required_permissions = {"GET": "subscriptions.subscription.view"}

    @extend_schema(
        responses=inline_serializer(
            "Subscription",
            {
                "plan_code": serializers.CharField(),
                "plan_name": serializers.CharField(),
                "status": serializers.CharField(),
                "entitlements": serializers.DictField(),
            },
        )
    )
    def get(self, request):
        sub = services.current_subscription()
        plan = services.plan_in_force()
        return Response(
            {
                "plan_code": plan.code,
                "plan_name": plan.name,
                "status": sub.status,
                "entitlements": services.entitlements(),
            }
        )
