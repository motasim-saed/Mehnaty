from django.conf import settings
from django.contrib.auth import logout
from django.core.cache import cache
from django.shortcuts import redirect
from django.urls import reverse
from django.utils import timezone

from .auth_flow import (
    PENDING_FLOW_COOKIE,
    PENDING_FLOW_MAX_AGE,
    encode_pending_flow_cookie,
    is_safe_resume_path,
    save_user_progress,
)


class SubscriptionStatusMiddleware:
    """التحقق من حالة الاشتراك الفعلية ومزامنتها، مع حفظ تقدم المستخدم واستعادة التدفق المعلّق."""

    def __init__(self, get_response):
        self.get_response = get_response

    def __call__(self, request):
        user = getattr(request, "user", None)
        if user is not None and getattr(user, "is_authenticated", False):
            if getattr(user, "is_blocked", False):
                logout(request)
                response = redirect("accounts:login")
                response.delete_cookie(PENDING_FLOW_COOKIE, path="/")
                return response
            try:
                user.refresh_subscription_status()
            except Exception:
                pass

        # أرشفة الوظائف المنتهية وحذف طلبات التوظيف المنتهية بشكل دوري خفيف عند القراءة (بدون Cron مدفوع)
        try:
            now = timezone.now()
            last = cache.get("seek_requests_purged_at")
            if last is None or (now - last).total_seconds() > 600:
                from jobs.services import purge_expired_jobs, purge_expired_seek_requests

                purge_expired_jobs()
                purge_expired_seek_requests()
                cache.set("seek_requests_purged_at", now, 3600)
        except Exception:
            pass

        response = self.get_response(request)

        # تطبيق الكوكي الموقّع للتدفق المعلّق (OTP / تعيين كلمة المرور) على الاستجابة
        pending_action = getattr(request, "_pending_flow_action", None)
        if pending_action == "CLEAR":
            response.delete_cookie(PENDING_FLOW_COOKIE, path="/")
        elif isinstance(pending_action, dict) and pending_action.get("uid"):
            try:
                cookie_val = encode_pending_flow_cookie(
                    pending_action["uid"],
                    pending_action.get("step", ""),
                    otp_verified_for=pending_action.get("otp_verified_for"),
                    otp_verified_at=pending_action.get("otp_verified_at"),
                )
                response.set_cookie(
                    PENDING_FLOW_COOKIE,
                    cookie_val,
                    max_age=PENDING_FLOW_MAX_AGE,
                    httponly=True,
                    samesite="Lax",
                    secure=not settings.DEBUG,
                    path="/",
                )
            except Exception:
                pass

        # حفظ آخر شاشة زارها المستخدم المسجّل لإعادته إليها عند الخروج والعودة
        if (
            user is not None
            and getattr(user, "is_authenticated", False)
            and request.method == "GET"
            and response.status_code == 200
            and "text/html" in response.get("Content-Type", "")
            and (not request.headers.get("HX-Request") or request.headers.get("HX-Boosted"))
            and request.headers.get("X-Requested-With") != "XMLHttpRequest"
        ):
            full_path = request.get_full_path()
            if is_safe_resume_path(full_path):
                try:
                    save_user_progress(user, url=full_path)
                except Exception:
                    pass

        return response
