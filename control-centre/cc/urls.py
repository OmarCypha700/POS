from django.contrib import admin
from django.http import HttpResponse
from django.urls import path
from django.views.generic import RedirectView

from cc.licensing import views as licensing_views
from cc.staff import views as staff_views


def healthz(request):
    return HttpResponse("ok", content_type="text/plain")


urlpatterns = [
    path("healthz", healthz),
    path("api/check-in", licensing_views.check_in, name="check-in"),
    path("sign-in/", staff_views.sign_in, name="sign-in"),
    path("sign-out/", staff_views.sign_out, name="sign-out"),
    path("admin/", admin.site.urls),
    path("", RedirectView.as_view(url="/admin/", permanent=False)),
]
