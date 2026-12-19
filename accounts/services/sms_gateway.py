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
import time
from datetime import datetime, timezone
from django.conf import settings
from django.core.cache import cache
from django.db import connection

logger = logging.getLogger(__name__)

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

    supabase_url = str(getattr(settings, "SUPABASE_URL", "") or os.getenv("SUPABASE_URL", "")).strip()
    supabase_key = str(getattr(settings, "SUPABASE_KEY", "") or os.getenv("SUPABASE_KEY", "")).strip()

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
    secret_token = str(
        getattr(settings, "GATEWAY_SECRET_TOKEN", None)
        or os.getenv("GATEWAY_SECRET_TOKEN", "")
    ).strip()

    if not secret_token:
        logger.error("[SMS Gateway] GATEWAY_SECRET_TOKEN غير مضبوط في متغيرات البيئة.")
        return {"success": False, "error": "إعدادات بوابة الرسائل غير مكتملة"}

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


_SCOPE_LOCK_DURATIONS = {
    1: (600, "10 دقائق"),
    2: (3600, "ساعة كاملة"),
    3: (86400, "24 ساعة"),
}


def extract_request_meta(request) -> tuple[str, str]:
    """استخراج عنوان IP ومعرّف الجلسة من الطلب لتتبع محاولات الـ OTP."""
    if request is None:
        return "", ""
    xff = request.META.get("HTTP_X_FORWARDED_FOR", "")
    ip = xff.split(",")[0].strip() if xff else request.META.get("REMOTE_ADDR", "")
    session_key = ""
    if hasattr(request, "session") and request.session is not None:
        session_key = request.session.session_key or ""
        if not session_key:
            try:
                request.session.save()
                session_key = request.session.session_key or ""
            except Exception:
                session_key = ""
    return str(ip or "").strip(), str(session_key or "").strip()


def _scope_lock_status(scope: str, identifier: str) -> dict | None:
    if not identifier:
        return None
    lock_data = cache.get(f"otp_lock:{scope}:{identifier}")
    if not isinstance(lock_data, dict):
        return None
    rem_sec = int(lock_data.get("locked_until_ts", 0) - time.time())
    if rem_sec <= 0:
        cache.delete(f"otp_lock:{scope}:{identifier}")
        return None
    tier = int(lock_data.get("tier", 1))
    return {
        "is_locked": True,
        "is_permanent": False,
        "remaining_seconds": rem_sec,
        "tier": tier,
        "failed_attempts": 5,
        "attempts_left": 0,
        "total_failed": tier * 5,
        "tier_label": lock_data.get("tier_label", "24 ساعة"),
    }


def _record_scope_failed_attempt(scope: str, identifier: str) -> dict | None:
    if not identifier:
        return None
    existing_lock = _scope_lock_status(scope, identifier)
    if existing_lock:
        return existing_lock

    fail_key = f"otp_fail:{scope}:{identifier}"
    state = cache.get(fail_key) or {"failed": 0, "tier": 0}
    failed = int(state.get("failed", 0)) + 1
    tier = int(state.get("tier", 0))

    if failed >= 5:
        new_tier = min(tier + 1, 3)
        duration_sec, tier_label = _SCOPE_LOCK_DURATIONS[new_tier]
        cache.set(fail_key, {"failed": 0, "tier": new_tier}, timeout=86400)
        cache.set(
            f"otp_lock:{scope}:{identifier}",
            {
                "locked_until_ts": time.time() + duration_sec,
                "tier": new_tier,
                "tier_label": tier_label,
            },
            timeout=duration_sec,
        )
        return {
            "is_locked": True,
            "just_locked": True,
            "is_permanent": False,
            "remaining_seconds": duration_sec,
            "tier": new_tier,
            "attempts_left": 0,
            "failed_attempts": 5,
            "total_failed": new_tier * 5,
            "tier_label": tier_label,
        }

    cache.set(fail_key, {"failed": failed, "tier": tier}, timeout=86400)
    return None


def _reset_scope_lockout(scope: str, identifier: str) -> None:
    if not identifier:
        return
    cache.delete(f"otp_fail:{scope}:{identifier}")
    cache.delete(f"otp_lock:{scope}:{identifier}")


def get_phone_lockout_status(phone_number: str, client_ip: str = "", session_key: str = "") -> dict:
    """
    فحص حالة قفل التحقق لرقم الهاتف وكذلك للجلسة وعنوان IP:
    - هل هو محظور مؤقتاً (10 دقائق، ساعة، أو 24 ساعة)؟
    - كم الثواني المتبقية لفك الحظر التلقائي؟
    - كم عدد المحاولات الخاطئة في المستوى الحالي والإجمالي؟
    """
    clean_phone = get_clean_phone(phone_number)
    ip_lock = _scope_lock_status("ip", client_ip)
    sess_lock = _scope_lock_status("session", session_key)

    phone_status = {
        "is_locked": False, "is_permanent": False, "remaining_seconds": 0,
        "tier": 0, "failed_attempts": 0, "attempts_left": 5, "total_failed": 0, "tier_label": ""
    }

    if clean_phone:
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
                if row:
                    failed_attempts, lock_tier, locked_until, _is_permanent = row
                    lock_tier = lock_tier or 0
                    failed_attempts = failed_attempts or 0

                    if locked_until:
                        now_dt = datetime.now(timezone.utc)
                        if locked_until > now_dt:
                            rem_sec = int((locked_until - now_dt).total_seconds())
                            _, tier_label = _SCOPE_LOCK_DURATIONS.get(lock_tier, (86400, "24 ساعة"))
                            total_failed = lock_tier * 5 if lock_tier in (1, 2, 3) else 15
                            phone_status = {
                                "is_locked": True,
                                "is_permanent": False,
                                "remaining_seconds": rem_sec,
                                "tier": lock_tier,
                                "failed_attempts": failed_attempts,
                                "attempts_left": 0,
                                "total_failed": total_failed,
                                "tier_label": tier_label,
                            }
                    if not phone_status["is_locked"]:
                        total_failed = (lock_tier * 5) + failed_attempts
                        tier_label = _SCOPE_LOCK_DURATIONS.get(lock_tier, (0, ""))[1]
                        phone_status = {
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

    locked_candidates = [s for s in (phone_status, ip_lock, sess_lock) if s and s.get("is_locked")]
    if locked_candidates:
        return max(locked_candidates, key=lambda s: s.get("remaining_seconds", 0))
    return phone_status


def record_failed_attempt(phone_number: str, client_ip: str = "", session_key: str = "") -> dict:
    """
    تسجيل محاولة إدخال كود خاطئة للرقم وكذلك لعنوان IP والجلسة:
    - 5 محاولات خاطئة أول مرة -> قفل 10 دقائق (المستوى 1)
    - 5 محاولات خاطئة ثاني مرة -> قفل ساعة كاملة (المستوى 2 - 10 محاولات إجمالية)
    - 5 محاولات خاطئة ثالث مرة -> قفل لمدة 24 ساعة (المستوى 3 - 15 محاولة إجمالية)
    """
    ip_res = _record_scope_failed_attempt("ip", client_ip)
    sess_res = _record_scope_failed_attempt("session", session_key)

    clean_phone = get_clean_phone(phone_number)
    if not clean_phone:
        locked_candidates = [s for s in (ip_res, sess_res) if s and s.get("is_locked")]
        if locked_candidates:
            return max(locked_candidates, key=lambda s: s.get("remaining_seconds", 0))
        return {"is_locked": False, "attempts_left": 5, "failed_attempts": 0, "total_failed": 0, "tier": 0}

    phone_res = None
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

            # فحص بلوغ 5 محاولات خاطئة
            if current_failed >= 5:
                if current_tier == 0:
                    # قفل لمدة 10 دقائق (المحاولة 5)
                    cursor.execute(
                        """
                        UPDATE otp_lockouts
                        SET failed_attempts = 0, lock_tier = 1,
                            is_permanent_locked = false,
                            locked_until = NOW() + INTERVAL '10 minutes',
                            updated_at = NOW()
                        WHERE phone = %s;
                        """,
                        [clean_phone]
                    )
                    phone_res = {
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
                    # قفل لمدة ساعة كاملة (60 دقيقة) (المحاولة 10)
                    cursor.execute(
                        """
                        UPDATE otp_lockouts
                        SET failed_attempts = 0, lock_tier = 2,
                            is_permanent_locked = false,
                            locked_until = NOW() + INTERVAL '1 hour',
                            updated_at = NOW()
                        WHERE phone = %s;
                        """,
                        [clean_phone]
                    )
                    phone_res = {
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
                    # المستوى الثالث: قفل لمدة 24 ساعة بدل القفل الدائم (المحاولة 15)
                    cursor.execute(
                        """
                        UPDATE otp_lockouts
                        SET failed_attempts = 0, lock_tier = 3,
                            is_permanent_locked = false,
                            locked_until = NOW() + INTERVAL '24 hours',
                            updated_at = NOW()
                        WHERE phone = %s;
                        """,
                        [clean_phone]
                    )
                    phone_res = {
                        "is_locked": True,
                        "just_locked": True,
                        "is_permanent": False,
                        "remaining_seconds": 86400,
                        "tier": 3,
                        "attempts_left": 0,
                        "failed_attempts": 5,
                        "total_failed": 15,
                        "tier_label": "24 ساعة",
                    }
            else:
                cursor.execute(
                    """
                    UPDATE otp_lockouts
                    SET failed_attempts = %s, is_permanent_locked = false, updated_at = NOW()
                    WHERE phone = %s;
                    """,
                    [current_failed, clean_phone]
                )
                total_failed = (current_tier * 5) + current_failed
                tier_label = _SCOPE_LOCK_DURATIONS.get(current_tier, (0, ""))[1]
                phone_res = {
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
        phone_res = {
            "is_locked": False, "attempts_left": 4, "failed_attempts": 1, "total_failed": 1, "tier": 0
        }

    locked_candidates = [s for s in (phone_res, ip_res, sess_res) if s and s.get("is_locked")]
    if locked_candidates:
        return max(locked_candidates, key=lambda s: s.get("remaining_seconds", 0))
    return phone_res


def reset_phone_lockout(phone_number: str, client_ip: str = "", session_key: str = "") -> None:
    """
    إعادة تصفير المحاولات الخاطئة عند نجاح التحقق بالرمز الصحيح.
    """
    _reset_scope_lockout("ip", client_ip)
    _reset_scope_lockout("session", session_key)
    clean_phone = get_clean_phone(phone_number)
    if not clean_phone:
        return
    try:
        with connection.cursor() as cursor:
            cursor.execute(
                """
                UPDATE otp_lockouts
                SET failed_attempts = 0,
                    lock_tier = 0,
                    is_permanent_locked = false,
                    locked_until = NULL,
                    updated_at = NOW()
                WHERE phone = %s;
                """,
                [clean_phone]
            )
    except Exception as e:
        logger.error(f"[SMS Gateway] تعذر تصفير القفل: {e}")


