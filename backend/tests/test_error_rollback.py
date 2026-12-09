"""A business error (DomainError) undoes what the request wrote before it (ATOMIC_REQUESTS).

Views marked non_atomic_requests keep what they committed on purpose (a counted wrong PIN,
a revoked session). Both kinds are checked through the full request path.
"""

import pytest
from django.db import transaction
from django.urls import path
from django.utils.decorators import method_decorator
from rest_framework.test import APIClient
from rest_framework.views import APIView

from apps.platform_core.errors import DomainError
from apps.platform_core.policy import PUBLIC
from apps.subscriptions.models import Plan


class WritesThenRefuses(APIView):
    authentication_classes = []
    required_permissions = {"POST": PUBLIC}

    def post(self, request):
        Plan.objects.create(code="rollback-check", name="Written before the error")
        raise DomainError("Refused after writing.", code="invalid_value")


@method_decorator(transaction.non_atomic_requests, name="dispatch")
class CommitsThenRefuses(APIView):
    authentication_classes = []
    required_permissions = {"POST": PUBLIC}

    def post(self, request):
        with transaction.atomic():
            Plan.objects.create(code="kept-on-purpose", name="Committed before the error")
        raise DomainError("Refused after committing.", code="invalid_value")


urlpatterns = [
    path("writes-then-refuses", WritesThenRefuses.as_view()),
    path("commits-then-refuses", CommitsThenRefuses.as_view()),
]


@pytest.mark.django_db(transaction=True)
@pytest.mark.urls("tests.test_error_rollback")
def test_business_error_undoes_earlier_writes():
    response = APIClient().post("/writes-then-refuses")
    assert response.status_code == 400
    assert response.json()["code"] == "invalid_value"
    assert not Plan.objects.filter(code="rollback-check").exists()


@pytest.mark.django_db(transaction=True)
@pytest.mark.urls("tests.test_error_rollback")
def test_non_atomic_view_keeps_what_it_committed():
    response = APIClient().post("/commits-then-refuses")
    assert response.status_code == 400
    assert Plan.objects.filter(code="kept-on-purpose").exists()
