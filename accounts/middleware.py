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
        return self.get_response(request)
