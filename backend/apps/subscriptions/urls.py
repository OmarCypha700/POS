from django.urls import path

from .api.views import SubscriptionView

urlpatterns = [path("subscription", SubscriptionView.as_view(), name="subscription")]
