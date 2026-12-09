from django.urls import path
from rest_framework.routers import SimpleRouter

from . import two_step
from .api.views import (
    CurrentDeviceRegisterView,
    DeviceViewSet,
    LoginView,
    LogoutView,
    MeView,
    MyPasswordView,
    MyRecoveryCodesView,
    MyTwoStepConfirmView,
    MyTwoStepDisableView,
    MyTwoStepSetupView,
    MyTwoStepView,
    RefreshView,
    TwoStepLoginView,
)

router = SimpleRouter(trailing_slash=False)
router.register("devices", DeviceViewSet, basename="device")

urlpatterns = [
    path("auth/login", LoginView.as_view(), name="auth-login"),
    path("auth/refresh", RefreshView.as_view(), name="auth-refresh"),
    path("auth/logout", LogoutView.as_view(), name="auth-logout"),
    path("auth/me", MeView.as_view(), name="auth-me"),
    path("auth/me/password", MyPasswordView.as_view(), name="auth-me-password"),
    path(
        "devices/current/register",
        CurrentDeviceRegisterView.as_view(),
        name="device-current-register",
    ),
    *router.urls,
]

# Two-step sign-in (step 5.5) is paused: its endpoints exist only when it is switched on.
if two_step.ENABLED:
    urlpatterns += [
        path("auth/login/two-step", TwoStepLoginView.as_view(), name="auth-login-two-step"),
        path("auth/me/two-step", MyTwoStepView.as_view(), name="auth-me-two-step"),
        path(
            "auth/me/two-step/setup",
            MyTwoStepSetupView.as_view(),
            name="auth-me-two-step-setup",
        ),
        path(
            "auth/me/two-step/confirm",
            MyTwoStepConfirmView.as_view(),
            name="auth-me-two-step-confirm",
        ),
        path(
            "auth/me/two-step/recovery-codes",
            MyRecoveryCodesView.as_view(),
            name="auth-me-two-step-recovery-codes",
        ),
        path(
            "auth/me/two-step/disable",
            MyTwoStepDisableView.as_view(),
            name="auth-me-two-step-disable",
        ),
    ]
