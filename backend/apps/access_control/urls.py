from django.urls import path
from rest_framework.routers import SimpleRouter

from apps.accounts import two_step

from .api.views import MemberViewSet, PermissionViewSet, RoleViewSet, TwoStepRequirementView

router = SimpleRouter(trailing_slash=False)
router.register("members", MemberViewSet, basename="member")
router.register("roles", RoleViewSet, basename="role")
router.register("permissions", PermissionViewSet, basename="permission")
urlpatterns = router.urls
if two_step.ENABLED:  # step 5.5, paused
    urlpatterns = [
        path("two-step/requirement", TwoStepRequirementView.as_view(), name="two-step-requirement"),
        *urlpatterns,
    ]
