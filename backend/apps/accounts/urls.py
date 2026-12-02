from django.urls import path
from rest_framework.routers import SimpleRouter

from .api.views import (
    CurrentDeviceRegisterView,
    DeviceViewSet,
    LoginView,
    LogoutView,
    MeView,
    RefreshView,
)

router = SimpleRouter(trailing_slash=False)
router.register("devices", DeviceViewSet, basename="device")

urlpatterns = [
    path("auth/login", LoginView.as_view(), name="auth-login"),
    path("auth/refresh", RefreshView.as_view(), name="auth-refresh"),
    path("auth/logout", LogoutView.as_view(), name="auth-logout"),
    path("auth/me", MeView.as_view(), name="auth-me"),
    path(
        "devices/current/register",
        CurrentDeviceRegisterView.as_view(),
        name="device-current-register",
    ),
    *router.urls,
]
