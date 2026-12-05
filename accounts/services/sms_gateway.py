"""
خدمة ربط بوابة الرسائل القصيرة لمنصة مهنتي (Mehnaty SMS Gateway Service)
مسؤولة عن:
1. إرسال طلبات الـ OTP إلى جدول sms_requests في سوبابيس ليقوم تطبيق الجوال بإرسالها فوراً عبر شريحة الـ SIM.
2. تحديث حالة الرسائل إلى "تم التحقق ✅" عند نجاح إدخال الرمز من المستخدم.
3. جلب معلومات البوابة (رقم الشريحة المعتمدة، حالة الاتصال) لعرضها للمستخدمين لطمأنتهم.
"""

import logging
import os
import re
from datetime import datetime, timezone
from django.conf import settings
from django.db import connection

logger = logging.getLogger(__name__)

DEFAULT_GATEWAY_SECRET_TOKEN = "Mehna!$%notfication_771"
DEFAULT_SUPABASE_URL = "https://dtulgengvuujagntdeld.supabase.co"
DEFAULT_SUPABASE_KEY = "sb_secret_Vln7_w9528dCTzYiGv_bcg_DRdV3tbh"

_supabase_client = None


def get_clean_phone(phone: str) -> str:
    """تنظيف وتوحيد صيغة رقم الهاتف."""
    if not phone:
        return ""
    # إزالة أي مسافات أو شرطات أو أقواس
    cleaned = re.sub(r"[\s\-\(\)]", "", str(phone).strip())
    return cleaned


def _get_supabase_client():
    """الحصول على عميل Supabase الرسمي إذا كان المفتاح متوفراً."""
    global _supabase_client
    if _supabase_client is not None:
        return _supabase_client

    supabase_url = getattr(settings, "SUPABASE_URL", "") or os.getenv("SUPABASE_URL", "") or DEFAULT_SUPABASE_URL
    supabase_key = getattr(settings, "SUPABASE_KEY", "") or os.getenv("SUPABASE_KEY", "") or DEFAULT_SUPABASE_KEY

    if supabase_url and supabase_key:
        try:
            from supabase import create_client
            # تنظيف الرابط وإزالة /rest/v1 أو أي شرطات مائلة في النهاية
            clean_url = supabase_url.replace("/rest/v1", "").rstrip("/")
            _supabase_client = create_client(clean_url, supabase_key)
            return _supabase_client
        except Exception as e:
            logger.warning(f"[SMS Gateway] تعذر تهيئة عميل Supabase: {e}")
    return None


def send_sms_otp(phone_number: str, code: str) -> dict:
    """
    إدراج طلب إرسال رسالة SMS في جدول sms_requests.
    يستقبله تطبيق الجوال فوراً عبر البث اللحظي (Supabase Realtime) ويرسله عبر الشريحة.
    """
    clean_phone = get_clean_phone(phone_number)
    secret_token = (
        getattr(settings, "GATEWAY_SECRET_TOKEN", None)
        or os.getenv("GATEWAY_SECRET_TOKEN", "")
        or DEFAULT_GATEWAY_SECRET_TOKEN
    )
    if not secret_token:
        secret_token = DEFAULT_GATEWAY_SECRET_TOKEN
    secret_token = str(secret_token).strip()

    if not clean_phone or not code:
        return {"success": False, "error": "رقم الهاتف أو الكود غير صالح"}

    # 1. عند الاتصال المباشر بـ PostgreSQL ندرج فوراً عبر الاتصال المفتوح لتجنب تأخير Supabase REST API
    if connection.vendor == "postgresql":
        try:
            with connection.cursor() as cursor:
                cursor.execute(
                    """
                    UPDATE sms_requests
                    SET status = 'superseded',
                        error = 'ملغي تلقائياً: تم طلب رمز أحدث'
                    WHERE phone = %s AND status = 'pending';
                    """,
                    [clean_phone],
                )
                cursor.execute(
                    """
                    INSERT INTO sms_requests (phone, code, secret_token, status, is_verified, created_at)
                    VALUES (%s, %s, %s, 'pending', false, NOW())
                    RETURNING id;
                    """,
                    [clean_phone, str(code), secret_token],
                )
                row = cursor.fetchone()
                req_id = row[0] if row else None
                logger.info(f"[SMS Gateway] تم إدراج طلب SMS للرقم {clean_phone} عبر اتصال قاعدة البيانات بنجاح.")
                return {"success": True, "request_id": str(req_id), "phone": clean_phone}
        except Exception as db_err:
            logger.warning(f"[SMS Gateway] تعذر الإدراج المباشر ({db_err}) — الانتقال إلى Supabase API.")

    # 2. المحاولة عبر عميل Supabase الرسمي (كاحتياط أو عند استخدام SQLite محلياً)
    client = _get_supabase_client()
    if client:
        try:
            payload = {
                "phone": clean_phone,
                "code": str(code),
                "secret_token": secret_token,
                "status": "pending",
                "is_verified": False,
                "created_at": datetime.now(timezone.utc).isoformat(),
            }
            res = client.table("sms_requests").insert(payload).execute()
            req_id = res.data[0]["id"] if res.data else None
            logger.info(f"[SMS Gateway] تم إرسال طلب SMS للرقم {clean_phone} عبر Supabase API بنجاح.")
            return {"success": True, "request_id": str(req_id), "phone": clean_phone}
        except Exception as err:
            logger.error(f"[SMS Gateway] فشل الإرسال عبر Supabase API: {err}")
            return {"success": False, "error": str(err)}

    return {"success": False, "error": "لا يتوفر اتصال بقاعدة البيانات أو Supabase API"}


def mark_sms_verified(phone_number: str, code: str) -> bool:
    """
    تحديث سجل الرسالة إلى verified في سوبابيس ليظهر في شاشة وسجل تطبيق الجوال.
    """
    clean_phone = get_clean_phone(phone_number)
    if not clean_phone or not code:
        return False

    now_iso = datetime.now(timezone.utc).isoformat()

    # اتصال مباشر بقاعدة البيانات أولاً عند استخدام PostgreSQL
    if connection.vendor == "postgresql":
        try:
            with connection.cursor() as cursor:
                cursor.execute(
                    """
                    UPDATE sms_requests
                    SET is_verified = true, verified_at = NOW(), status = 'verified'
                    WHERE phone = %s AND code = %s;
                    """,
                    [clean_phone, str(code)],
                )
                return True
        except Exception as db_err:
            logger.warning(f"[SMS Gateway] تعذر التحديث المباشر ({db_err}) — الانتقال إلى Supabase API.")

    # محاولة عبر عميل Supabase
    client = _get_supabase_client()
    if client:
        try:
            client.table("sms_requests").update({
                "is_verified": True,
                "verified_at": now_iso,
                "status": "verified"
            }).eq("phone", clean_phone).eq("code", str(code)).execute()
            logger.info(f"[SMS Gateway] تم تحديث حالة التحقق بنجاح للرقم {clean_phone}.")
            return True
        except Exception as err:
            logger.error(f"[SMS Gateway] تعذر التحديث عبر Supabase API: {err}")

    return False


def get_gateway_sim_info() -> dict:
    """
    جلب معلومات البوابة المعتمدة (رقم الشريحة، وحالة الاتصال).
    تُستخدم لطمأنة المستخدم وعرض رقم الشريحة التي سترسل الكود.
    """
    # استعلام مباشر أولاً عند استخدام PostgreSQL
    if connection.vendor == "postgresql":
        try:
            with connection.cursor() as cursor:
                cursor.execute(
                    """
                    SELECT sim_number, online, is_verified, is_active
                    FROM gateway_servers
                    WHERE id = 'primary_sim'
                    LIMIT 1;
                    """
                )
                row = cursor.fetchone()
                if row:
                    return {
                        "sim_number": row[0],
                        "online": bool(row[1]),
                        "is_verified": bool(row[2]),
                        "is_active": bool(row[3]),
                    }
        except Exception as e:
            logger.debug(f"[SMS Gateway] تعذر جلب معلومات البوابة مباشرة: {e}")

    # محاولة عبر عميل Supabase
    client = _get_supabase_client()
    if client:
        try:
            res = client.table("gateway_servers").select("*").eq("id", "primary_sim").execute()
            if res.data:
                return res.data[0]
        except Exception:
            pass

    return {}


def get_phone_lockout_status(phone_number: str) -> dict:
    """
    فحص حالة قفل التحقق لرقم الهاتف:
    - هل هو محظور نهائياً (المستوى 3 -> خدمة العملاء)؟
    - هل هو محظور مؤقتاً (10 دقائق أو ساعة)؟
    - كم الثواني المتبقية لفك الحظر التلقائي؟
    - كم عدد المحاولات الخاطئة في المستوى الحالي والإجمالي؟
    """
    clean_phone = get_clean_phone(phone_number)
    if not clean_phone:
        return {
            "is_locked": False, "is_permanent": False, "remaining_seconds": 0,
            "tier": 0, "failed_attempts": 0, "attempts_left": 5, "total_failed": 0, "tier_label": ""
        }

    try:
        with connection.cursor() as cursor:
            cursor.execute(
                """
                SELECT failed_attempts, lock_tier, locked_until, is_permanent_locked
                FROM otp_lockouts
                WHERE phone = %s;
                """,
                [clean_phone]
            )
            row = cursor.fetchone()
            if not row:
                return {
                    "is_locked": False, "is_permanent": False, "remaining_seconds": 0,
                    "tier": 0, "failed_attempts": 0, "attempts_left": 5, "total_failed": 0, "tier_label": ""
                }

            failed_attempts, lock_tier, locked_until, is_permanent = row
            is_permanent = bool(is_permanent)
            lock_tier = lock_tier or 0
            failed_attempts = failed_attempts or 0

            if is_permanent:
                return {
                    "is_locked": True,
                    "is_permanent": True,
                    "remaining_seconds": 0,
                    "tier": 3,
                    "failed_attempts": failed_attempts,
                    "attempts_left": 0,
                    "total_failed": 15,
                    "tier_label": "حظر دائم — خدمة العملاء",
                }

            if locked_until:
                now_dt = datetime.now(timezone.utc)
                if locked_until > now_dt:
                    rem_sec = int((locked_until - now_dt).total_seconds())
                    tier_label = "10 دقائق" if lock_tier == 1 else "ساعة كاملة"
                    total_failed = 5 if lock_tier == 1 else 10
                    return {
                        "is_locked": True,
                        "is_permanent": False,
                        "remaining_seconds": rem_sec,
                        "tier": lock_tier,
                        "failed_attempts": failed_attempts,
                        "attempts_left": 0,
                        "total_failed": total_failed,
                        "tier_label": tier_label,
                    }

            total_failed = (lock_tier * 5) + failed_attempts
            tier_label = "10 دقائق" if lock_tier == 1 else ("ساعة كاملة" if lock_tier == 2 else "")
            return {
                "is_locked": False,
                "is_permanent": False,
                "remaining_seconds": 0,
                "tier": lock_tier,
                "failed_attempts": failed_attempts,
                "attempts_left": max(0, 5 - failed_attempts),
                "total_failed": total_failed,
                "tier_label": tier_label,
            }
    except Exception as e:
        logger.error(f"[SMS Gateway] تعذر فحص حالة القفل: {e}")
        return {
            "is_locked": False, "is_permanent": False, "remaining_seconds": 0,
            "tier": 0, "failed_attempts": 0, "attempts_left": 5, "total_failed": 0, "tier_label": ""
        }


def record_failed_attempt(phone_number: str) -> dict:
    """
    تسجيل محاولة إدخال كود خاطئة:
    - 5 محاولات خاطئة أول مرة -> قفل 10 دقائق (المستوى 1)
    - 5 محاولات خاطئة ثاني مرة -> قفل ساعة كاملة (المستوى 2 - 10 محاولات إجمالية)
    - 5 محاولات خاطئة ثالث مرة -> قفل دائم يتطلب التواصل مع خدمة العملاء (المستوى 3 - 15 محاولة إجمالية)
    """
    clean_phone = get_clean_phone(phone_number)
    if not clean_phone:
        return {"is_locked": False, "attempts_left": 5, "failed_attempts": 0, "total_failed": 0, "tier": 0}

    now_dt = datetime.now(timezone.utc)
    try:
        with connection.cursor() as cursor:
            cursor.execute(
                """
                SELECT failed_attempts, lock_tier, is_permanent_locked
                FROM otp_lockouts
                WHERE phone = %s;
                """,
                [clean_phone]
            )
            row = cursor.fetchone()
            if not row:
                current_failed = 1
                current_tier = 0
                is_perm = False
                cursor.execute(
                    """
                    INSERT INTO otp_lockouts (phone, failed_attempts, lock_tier, is_permanent_locked, updated_at)
                    VALUES (%s, 1, 0, false, NOW());
                    """,
                    [clean_phone]
                )
            else:
                current_failed = (row[0] or 0) + 1
                current_tier = row[1] or 0
                is_perm = bool(row[2])

            if is_perm:
                return {
                    "is_locked": True,
                    "is_permanent": True,
                    "remaining_seconds": 0,
                    "tier": 3,
                    "attempts_left": 0,
                    "failed_attempts": 0,
                    "total_failed": 15,
                    "tier_label": "حظر دائم — خدمة العملاء",
                }

            # فحص بلوغ 5 محاولات خاطئة
            if current_failed >= 5:
                if current_tier == 0:
                    new_tier = 1
                    # قفل لمدة 10 دقائق (المحاولة 5)
                    cursor.execute(
                        """
                        UPDATE otp_lockouts
                        SET failed_attempts = 0, lock_tier = 1,
                            locked_until = NOW() + INTERVAL '10 minutes',
                            updated_at = NOW()
                        WHERE phone = %s;
                        """,
                        [clean_phone]
                    )
                    return {
                        "is_locked": True,
                        "just_locked": True,
                        "is_permanent": False,
                        "remaining_seconds": 600,
                        "tier": 1,
                        "attempts_left": 0,
                        "failed_attempts": 5,
                        "total_failed": 5,
                        "tier_label": "10 دقائق",
                    }
                elif current_tier == 1:
                    new_tier = 2
                    # قفل لمدة ساعة كاملة (60 دقيقة) (المحاولة 10)
                    cursor.execute(
                        """
                        UPDATE otp_lockouts
                        SET failed_attempts = 0, lock_tier = 2,
                            locked_until = NOW() + INTERVAL '1 hour',
                            updated_at = NOW()
                        WHERE phone = %s;
                        """,
                        [clean_phone]
                    )
                    return {
                        "is_locked": True,
                        "just_locked": True,
                        "is_permanent": False,
                        "remaining_seconds": 3600,
                        "tier": 2,
                        "attempts_left": 0,
                        "failed_attempts": 5,
                        "total_failed": 10,
                        "tier_label": "ساعة كاملة",
                    }
                else:
                    # المستوى الثالث: قفل نهائي يوجه لخدمة العملاء (المحاولة 15)
                    cursor.execute(
                        """
                        UPDATE otp_lockouts
                        SET failed_attempts = 0, lock_tier = 3,
                            is_permanent_locked = true,
                            locked_until = NULL,
                            updated_at = NOW()
                        WHERE phone = %s;
                        """,
                        [clean_phone]
                    )
                    return {
                        "is_locked": True,
                        "just_locked": True,
                        "is_permanent": True,
                        "remaining_seconds": 0,
                        "tier": 3,
                        "attempts_left": 0,
                        "failed_attempts": 5,
                        "total_failed": 15,
                        "tier_label": "حظر دائم — خدمة العملاء",
                    }
            else:
                cursor.execute(
                    """
                    UPDATE otp_lockouts
                    SET failed_attempts = %s, updated_at = NOW()
                    WHERE phone = %s;
                    """,
                    [current_failed, clean_phone]
                )
                total_failed = (current_tier * 5) + current_failed
                tier_label = "10 دقائق" if current_tier == 1 else ("ساعة كاملة" if current_tier == 2 else "")
                return {
                    "is_locked": False,
                    "just_locked": False,
                    "is_permanent": False,
                    "remaining_seconds": 0,
                    "tier": current_tier,
                    "attempts_left": max(0, 5 - current_failed),
                    "failed_attempts": current_failed,
                    "total_failed": total_failed,
                    "tier_label": tier_label,
                }
    except Exception as e:
        logger.error(f"[SMS Gateway] تعذر تسجيل المحاولة الخاطئة: {e}")
        return {
            "is_locked": False, "attempts_left": 4, "failed_attempts": 1, "total_failed": 1, "tier": 0
        }


def reset_phone_lockout(phone_number: str) -> None:
    """
    إعادة تصفير المحاولات الخاطئة عند نجاح التحقق بالرمز الصحيح.
    """
    clean_phone = get_clean_phone(phone_number)
    if not clean_phone:
        return
    try:
        with connection.cursor() as cursor:
            # نصفر المحاولات الخاطئة ونخفض المستوى تدريجياً
            cursor.execute(
                """
                UPDATE otp_lockouts
                SET failed_attempts = 0,
                    locked_until = NULL,
                    updated_at = NOW()
                WHERE phone = %s AND is_permanent_locked = false;
                """,
                [clean_phone]
            )
    except Exception as e:
        logger.error(f"[SMS Gateway] تعذر تصفير القفل: {e}")


