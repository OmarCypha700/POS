from rest_framework.routers import SimpleRouter

from .api.views import MemberViewSet, PermissionViewSet, RoleViewSet

router = SimpleRouter(trailing_slash=False)
router.register("members", MemberViewSet, basename="member")
router.register("roles", RoleViewSet, basename="role")
router.register("permissions", PermissionViewSet, basename="permission")
urlpatterns = router.urls
