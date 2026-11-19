from django.core.cache import cache
from django.utils import timezone


class SubscriptionStatusMiddleware:
    """التحقق من حالة الاشتراك الفعلية عند كل طلب/حدث ومزامنتها مع الحساب."""

    def __init__(self, get_response):
        self.get_response = get_response

    def __call__(self, request):
        user = getattr(request, "user", None)
        if user is not None and getattr(user, "is_authenticated", False):
            try:
                user.refresh_subscription_status()
            except Exception:
                pass

        # حذف طلبات التوظيف المنتهية بشكل دوري خفيف (مرة كل 10 دقائق)
        try:
            last = cache.get("seek_requests_purged_at")
            now = timezone.now()
            if last is None or (now - last).total_seconds() > 600:
                from jobs.services import purge_expired_seek_requests

                purge_expired_seek_requests()
                cache.set("seek_requests_purged_at", now, 3600)
        except Exception:
            pass

        return self.get_response(request)
