from django.contrib.auth.views import LogoutView
from django.urls import include, path
from rest_framework.routers import DefaultRouter

from . import views
from .api import ShopListAPI, WorkerListAPI
from .views import views_gateway

app_name = "accounts"

router = DefaultRouter()
router.register("workers", WorkerListAPI, basename="api-workers")
router.register("shops", ShopListAPI, basename="api-shops")

urlpatterns = [
    path("register/", views.register_choice, name="register_choice"),
    # دخول مستقل لكل فورم: المهن لحاله والأكاديمي لحاله
    path("register/professional/", views.register_professional, name="register_professional"),
    path("register/academic/", views.register_academic, name="register_academic"),
    path("academic/onboarding/", views.academic_onboarding, name="academic_onboarding"),
    path("academic/onboarding/skills/", views.academic_onboarding_skills, name="academic_onboarding_skills"),
    path("register/worker/", views.register_worker, name="register_worker"),
    path("register/shop/", views.register_shop, name="register_shop"),
    path("register/institution/", views.register_institution, name="register_institution"),
    path("verify/", views.verify_otp, name="verify_otp"),
    path("help/", views.help_page, name="help"),
    path("terms/", views.terms_page, name="terms"),
    path("privacy/", views.privacy_page, name="privacy"),
    path("verify/resend/", views.resend_otp, name="resend_otp"),
    path("login/", views.login_view, name="login"),
    path("forgot-password/", views.forgot_password_view, name="forgot_password"),
    path("set-password/", views.set_password_view, name="set_password"),
    path("change-password/", views.change_password_view, name="change_password"),
    path("settings/", views.settings_view, name="settings"),
    path("delete-account/", views.delete_account_request, name="delete_account_request"),
    path("delete-account/confirm/", views.delete_account_confirm, name="delete_account_confirm"),
    path("delete-account/execute/", views.delete_account_execute, name="delete_account_execute"),
    path("account-deleted/", views.account_deleted, name="account_deleted"),
    path("notifications/", views.notifications_list_view, name="notifications"),
    path("notifications/mark-all-read/", views.mark_all_notifications_read, name="notifications_mark_all_read"),
    path("notifications/delete-all-read/", views.delete_all_read_notifications, name="notifications_delete_all_read"),
    path("notifications/<int:pk>/read/", views.mark_notification_read, name="notification_mark_read"),
    path("notifications/<int:pk>/delete/", views.delete_notification, name="notification_delete"),
    path("api/notifications/live/", views.api_live_notifications, name="api_live_notifications"),
    path("api/push/subscribe/", views.api_push_subscribe, name="api_push_subscribe"),
    path("api/push/status/", views.api_push_status, name="api_push_status"),
    path("api/push/unsubscribe/", views.api_push_unsubscribe, name="api_push_unsubscribe"),
    path("logout/", LogoutView.as_view(next_page="home"), name="logout"),
    path("dashboard/", views.dashboard, name="dashboard"),
    path("complete-profile/", views.complete_profile, name="complete_profile"),
    path("upload-cv/", views.upload_cv, name="upload_cv"),
    path("cv/<int:user_id>/", views.worker_cv_download, name="worker_cv_download"),
    path("pending-applicants/", views.pending_applicants, name="pending_applicants"),
    path("pending-applicants/<int:pk>/review/", views.review_applicant, name="review_applicant"),
    path("verification/fix/", views.fix_verification, name="fix_verification"),
    path("shops/", views.shop_list, name="shop_list"),  # للعمال فقط
    path("workers/", views.worker_list, name="worker_list"),  # لأصحاب المحلات والمؤسسات
    path("u/<str:username>/", views.profile_detail, name="profile_detail"),
    path("u/<str:username>/rate/", views.rate_user, name="rate_user"),
    path("supermehnaty/discovery-stats/", views.discovery_stats_view, name="admin_discovery_stats"),
    path("supermehnaty/referrals/", views.referrals_dashboard_view, name="admin_referrals"),
    path("request-role/", views.request_activity_role, name="request_activity_role"),
    path("api/counters/", views.subscription_counters, name="subscription_counters"),
    path("api/gateway/pending/", views_gateway.api_gateway_pending, name="api_gateway_pending"),
    path("api/gateway/status/", views_gateway.api_gateway_update_status, name="api_gateway_update_status"),
    path("api/gateway/heartbeat/", views_gateway.api_gateway_heartbeat, name="api_gateway_heartbeat"),
    path("api/", include(router.urls)),
]
