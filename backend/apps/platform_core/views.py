from django.db import connection
from drf_spectacular.utils import extend_schema, inline_serializer
from rest_framework import serializers
from rest_framework.response import Response
from rest_framework.views import APIView

from .policy import PUBLIC

_STATUS = inline_serializer("HealthStatus", {"status": serializers.CharField()})


class HealthView(APIView):
    """Process is up. No auth, no dependencies."""

    authentication_classes = []
    required_permissions = {"GET": PUBLIC}

    @extend_schema(responses=_STATUS, auth=[])
    def get(self, request):
        return Response({"status": "ok"})


class ReadyView(APIView):
    """Ready to serve: database reachable."""

    authentication_classes = []
    required_permissions = {"GET": PUBLIC}

    @extend_schema(responses=_STATUS, auth=[])
    def get(self, request):
        with connection.cursor() as cursor:
            cursor.execute("SELECT 1")
        return Response({"status": "ready"})
