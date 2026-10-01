from django.urls import include, path
from rest_framework.routers import DefaultRouter

from . import views
from .api import JobViewSet

app_name = "jobs"

router = DefaultRouter()
router.register("api/jobs", JobViewSet, basename="api-jobs")

urlpatterns = [
    path("", views.job_list, name="job_list"),
    path("new/", views.job_create, name="job_create"),
    path("<int:pk>/", views.job_detail, name="job_detail"),
    path("<int:pk>/apply/", views.job_apply, name="job_apply"),
    path("my-applications/", views.my_applications, name="my_applications"),
    path("<int:pk>/applications/", views.received_applications, name="received_applications"),
    path(
        "applications/<int:pk>/<str:decision>/",
        views.application_decision,
        name="application_decision",
    ),
    path("", include(router.urls)),
]
