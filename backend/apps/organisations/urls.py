from django.urls import path
from rest_framework.routers import SimpleRouter

from .api.views import (
    BranchViewSet,
    DisplayAdminView,
    DisplaySlideViewSet,
    FeaturesView,
    OrganisationView,
    RegisterViewSet,
    TillDisplayView,
)

router = SimpleRouter(trailing_slash=False)
router.register("branches", BranchViewSet, basename="branch")
router.register("registers", RegisterViewSet, basename="register")
router.register("display-slides", DisplaySlideViewSet, basename="display-slide")

urlpatterns = [
    path("organisation", OrganisationView.as_view(), name="organisation"),
    path("organisation/features", FeaturesView.as_view(), name="organisation-features"),
    path("organisation/display", DisplayAdminView.as_view(), name="organisation-display"),
    path("display", TillDisplayView.as_view(), name="display"),
    *router.urls,
]
