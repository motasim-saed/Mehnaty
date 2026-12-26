"""
إرسال Web Push حقيقي عبر pywebpush + VAPID.
يُستدعى من create_user_notification لإيصال الإشعار حتى مع إغلاق المتصفح.
"""
import json
import logging

from django.conf import settings

logger = logging.getLogger(__name__)


def send_web_push(user, title: str, body: str, url: str = "/") -> int:
    """
    يرسل Web Push لجميع أجهزة المستخدم المسجّلة.
    يعيد عدد الأجهزة التي وصل إليها الإشعار بنجاح.
    """
    from accounts.models import WebPushDevice  # تجنب الاستيراد الدائري

    if not getattr(settings, "VAPID_PRIVATE_KEY", ""):
        logger.warning("[WebPush] VAPID_PRIVATE_KEY غير محدد — تم تخطي الإرسال.")
        return 0

    devices = WebPushDevice.objects.filter(user=user, is_active=True)
    if not devices.exists():
        return 0

    try:
        from pywebpush import webpush, WebPushException
    except ImportError:
        logger.error("[WebPush] مكتبة pywebpush غير مثبّتة.")
        return 0

    success_count = 0
    for device in devices:
        try:
            webpush(
                subscription_info={
                    "endpoint": device.endpoint,
                    "keys": {
                        "p256dh": device.p256dh,
                        "auth": device.auth,
                    },
                },
                data=json.dumps(
                    {
                        "title": title,
                        "body": body,
                        # نسخة قديمة من الـ SW كانت تقرأ "message" — نرسل الاثنين لضمان الظهور.
                        "message": body,
                        "url": url,
                        "icon": "/static/images/icon-192.png",
                        "badge": "/static/images/badge-96.png",
                        "tag": f"mehnaty-{user.pk}",
                    },
                    ensure_ascii=False,
                ),
                vapid_private_key=settings.VAPID_PRIVATE_KEY,
                vapid_claims={
                    "sub": f"mailto:{getattr(settings, 'VAPID_CLAIMS_EMAIL', 'admin@mehnaty.com')}",
                },
                content_encoding="aes128gcm",
            )
            success_count += 1
            logger.debug(f"[WebPush] ✅ أُرسل للجهاز {device.pk} (المستخدم: {user.pk})")

        except Exception as e:
            # احذف الجهاز إذا انتهت صلاحية الاشتراك أو رُفض
            status_code = None
            if hasattr(e, "response") and e.response is not None:
                status_code = e.response.status_code
            elif hasattr(e, "args") and e.args:
                # بعض الإصدارات ترمي WebPushException مع status في الرسالة
                try:
                    status_code = int(str(e).split("status code=")[1].split(",")[0])
                except Exception:
                    pass

            if status_code in (404, 410):
                logger.info(
                    f"[WebPush] 🗑️ حذف جهاز منتهي الصلاحية {device.pk} (HTTP {status_code})"
                )
                device.delete()
            else:
                logger.warning(
                    f"[WebPush] ⚠️ فشل الإرسال للجهاز {device.pk}: {e}"
                )

    return success_count

