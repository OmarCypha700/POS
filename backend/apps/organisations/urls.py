from django.urls import path
from rest_framework.routers import SimpleRouter

from .api.views import BranchViewSet, OrganisationView, RegisterViewSet

router = SimpleRouter(trailing_slash=False)
router.register("branches", BranchViewSet, basename="branch")
router.register("registers", RegisterViewSet, basename="register")

urlpatterns = [
    path("organisation", OrganisationView.as_view(), name="organisation"),
    *router.urls,
]
