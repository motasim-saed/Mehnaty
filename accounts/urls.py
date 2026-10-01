from django.contrib.auth.views import LogoutView
from django.urls import include, path
from rest_framework.routers import DefaultRouter

from . import views
from .api import ShopListAPI, WorkerListAPI

app_name = "accounts"

router = DefaultRouter()
router.register("api/workers", WorkerListAPI, basename="api-workers")
router.register("api/shops", ShopListAPI, basename="api-shops")

urlpatterns = [
    path("register/", views.register_choice, name="register_choice"),
    path("register/worker/", views.register_worker, name="register_worker"),
    path("register/shop/", views.register_shop, name="register_shop"),
    path("login/", views.CustomLoginView.as_view(), name="login"),
    path("logout/", LogoutView.as_view(), name="logout"),
    path("dashboard/", views.dashboard, name="dashboard"),
    path("shops/", views.shop_list, name="shop_list"),  # للعمال فقط
    path("workers/", views.worker_list, name="worker_list"),  # لأصحاب المحلات فقط
    path("u/<str:username>/", views.profile_detail, name="profile_detail"),
    path("", include(router.urls)),
]
