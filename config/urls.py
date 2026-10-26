from django.conf import settings
from django.conf.urls.static import static
from django.contrib import admin
from django.http import JsonResponse
from django.shortcuts import redirect
from django.urls import include, path

from accounts.views import home, admin_dashboard

urlpatterns = [
    path(".well-known/appspecific/com.chrome.devtools.json", lambda r: JsonResponse({})),
    path("supermehnaty/dashboard/", admin_dashboard, name="admin_dashboard"),
    path("supermehnaty/", admin.site.urls),
    path("admin/", lambda r: redirect("admin:index")),
    path("", home, name="home"),
    path("accounts/", include("accounts.urls")),
    path("jobs/", include("jobs.urls")),
]

# if settings.DEBUG:
    # import debug_toolbar
    # urlpatterns = [path("__debug__/", include(debug_toolbar.urls))] + urlpatterns

if settings.DEBUG and not settings.MEDIA_URL.startswith("http"):
    urlpatterns += static(settings.MEDIA_URL, document_root=settings.MEDIA_ROOT)
