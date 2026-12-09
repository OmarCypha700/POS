from django.urls import path

from .api.views import InstallationView, SignupView

urlpatterns = [
    path("auth/signup", SignupView.as_view(), name="auth-signup"),
    path("auth/installation", InstallationView.as_view(), name="auth-installation"),
]
