from django.urls import path

from .api.views import SignupView

urlpatterns = [path("auth/signup", SignupView.as_view(), name="auth-signup")]
