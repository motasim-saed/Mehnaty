from django.urls import include, path
from rest_framework.routers import DefaultRouter

from . import views, views_seek
from .api import JobViewSet

app_name = "jobs"

router = DefaultRouter()
router.register("jobs", JobViewSet, basename="api-jobs")

urlpatterns = [
    path("", views.job_list, name="job_list"),
    path("new/", views.job_create, name="job_create"),
    path("applicants/", views.employer_applicants, name="employer_applicants"),
    path("<int:pk>/", views.job_detail, name="job_detail"),
    path("<int:pk>/edit/", views.job_edit, name="job_edit"),
    path("<int:pk>/delete/", views.job_delete, name="job_delete"),
    path("<int:pk>/apply/", views.job_apply, name="job_apply"),
    path("my-applications/", views.my_applications, name="my_applications"),
    path("<int:pk>/applications/", views.received_applications, name="received_applications"),
    path(
        "applications/<int:pk>/<str:decision>/",
        views.application_decision,
        name="application_decision",
    ),
    # — نظام طلب وظيفة مباشر (الشاشة الرئيسية) —
    path("seek/", views_seek.seek_job_step1, name="seek_step1"),
    path("seek/<int:activity_id>/", views_seek.seek_job_step2, name="seek_step2"),
    path("seek/<int:activity_id>/<int:role_id>/shops/", views_seek.seek_job_step3, name="seek_step3"),
    path("seek/submit/", views_seek.seek_job_submit, name="seek_submit"),
    path("seek/my-requests/", views_seek.my_seek_requests, name="my_seek_requests"),
    path("seek/inbox/", views_seek.seek_inbox, name="seek_inbox"),
    path("seek/inbox/grouped/", views_seek.seek_inbox_grouped, name="seek_inbox_grouped"),
    path("seek/requests/<int:pk>/<str:decision>/", views_seek.seek_decision, name="seek_decision"),
    # — باقات الاشتراكات —
    path("plans/", views_seek.subscription_plans, name="subscription_plans"),
    # — API —
    path("api/roles/<int:activity_id>/", views_seek.api_get_roles, name="api_get_roles"),
    path("api/shops/<int:activity_id>/", views_seek.api_get_shops_for_activity, name="api_get_shops"),
    path("api/live-status/", views.live_job_status, name="live_job_status"),
    # — تصفح الوظائف الفرعية حسب الفئة/النوع —
    path("categories/", views_seek.list_activity_categories, name="list_activity_categories"),
    path("categories/<int:category_id>/", views_seek.browse_activity_category, name="browse_activity_category"),
    path("institution-types/", views_seek.list_institution_types, name="list_institution_types"),
    path("institution-types/<int:type_id>/", views_seek.browse_institution_type, name="browse_institution_type"),
    path("api/", include(router.urls)),
]

