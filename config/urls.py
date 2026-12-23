from django.conf import settings
from django.conf.urls.static import static
from django.contrib import admin
from django.http import JsonResponse
from django.shortcuts import redirect
from django.urls import include, path

from accounts.views import (
    home,
    admin_dashboard,
    admin_relations,
    admin_role_requests,
    admin_subscriptions_view,
    admin_professions,
    admin_specializations,
    admin_institutions,
    admin_shops,
    discovery_stats_view,
    referrals_dashboard_view,
    service_worker,
    sitemap,
    robots,
)

urlpatterns = [
    path("sw.js", service_worker, name="service_worker"),
    path(".well-known/appspecific/com.chrome.devtools.json", lambda r: JsonResponse({})),
    path("supermehnaty/dashboard/", admin_dashboard, name="admin_dashboard"),
    path("supermehnaty/professions/", admin_professions, name="admin_professions"),
    path("supermehnaty/specializations/", admin_specializations, name="admin_specializations"),
    path("supermehnaty/institutions/", admin_institutions, name="admin_institutions"),
    path("supermehnaty/shops/", admin_shops, name="admin_shops"),
    path("supermehnaty/subscriptions/", admin_subscriptions_view, name="admin_subscriptions"),
    path("supermehnaty/relations/", admin_relations, name="admin_relations"),
    path("supermehnaty/role-requests/", admin_role_requests, name="admin_role_requests"),
    path("supermehnaty/discovery-stats/", discovery_stats_view, name="admin_discovery_stats"),
    path("supermehnaty/referrals/", referrals_dashboard_view, name="admin_referrals"),
    path("supermehnaty/", admin.site.urls),
    path("admin/", lambda r: redirect("admin:index")),
    path("sitemap.xml", sitemap, name="sitemap"),
    path("robots.txt", robots, name="robots"),
    path("", home, name="home"),
    path("accounts/", include("accounts.urls")),
    path("accounts/", include("trust.urls")),
    path("jobs/", include("jobs.urls")),
]

if settings.DEBUG and not settings.MEDIA_URL.startswith("http"):
    urlpatterns += static(settings.MEDIA_URL, document_root=settings.MEDIA_ROOT)
