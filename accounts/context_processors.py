from accounts.models import PlatformSettings
from django.conf import settings as django_settings


def push_config(request):
    """يمرر مفتاح VAPID العام لجميع القوالب لتفعيل Web Push."""
    return {
        "VAPID_PUBLIC_KEY": getattr(django_settings, "VAPID_PUBLIC_KEY", ""),
    }


def platform_settings(request):
    """جعل إعدادات المنصة وقنوات الدعم والإشعارات متاحة في جميع القوالب والفوتر."""
    try:
        settings = PlatformSettings.get_settings()
    except Exception:
        settings = None
    subscription_info = None
    live_counters = []
    unread_notifications_count = 0
    user = getattr(request, "user", None)
    if user is not None and getattr(user, "is_authenticated", False):
        try:
            subscription_info = user.get_subscription_details()
            request.subscription_info = subscription_info
            live_counters = user.get_live_counters(info=subscription_info)
        except Exception:
            subscription_info = None
        if not (getattr(user, "is_staff", False) or getattr(user, "is_superuser", False)):
            try:
                from accounts.models import NotificationRecipient
                unread_notifications_count = NotificationRecipient.objects.filter(
                    user=user, is_read=False, is_deleted=False
                ).count()
            except Exception:
                unread_notifications_count = 0
    return {
        "platform_settings": settings,
        "subscription_info": subscription_info,
        "live_counters": live_counters,
        "unread_notifications_count": unread_notifications_count,
    }
