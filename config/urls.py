from django.conf import settings
from django.conf.urls.static import static
from django.contrib import admin
from django.http import JsonResponse
from django.urls import include, path

from accounts.views import home

urlpatterns = [
    # صامت للطلبات الداخلية لأدوات مطور Chrome DevTools
    path(".well-known/appspecific/com.chrome.devtools.json", lambda r: JsonResponse({})),
    path("admin/", admin.site.urls),
    path("", home, name="home"),
    path("accounts/", include("accounts.urls")),
    path("jobs/", include("jobs.urls")),
]

if settings.DEBUG:
    urlpatterns += static(settings.MEDIA_URL, document_root=settings.MEDIA_ROOT)
