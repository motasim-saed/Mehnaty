"""أدوات إدارة تدفق التحقق وحفظ تقدم المستخدم واستعادته بعد إغلاق المتصفح."""

import re
from urllib.parse import urlsplit

from django.core import signing
from django.urls import Resolver404, resolve

PENDING_FLOW_COOKIE = "mehnaty_pending_flow"
PENDING_FLOW_SALT = "mehnaty.pending_flow.v1"
PENDING_FLOW_MAX_AGE = 7 * 24 * 3600  # 7 أيام

EXCLUDED_RESUME_PREFIXES = (
    "/static/",
    "/media/",
    "/sw.js",
    "/supermehnaty/",
    "/admin/",
    "/accounts/login",
    "/accounts/logout",
    "/accounts/register",
    "/accounts/verify",
    "/accounts/forgot-password",
    "/accounts/set-password",
    "/accounts/otp-login",
    "/accounts/api/",
    "/jobs/api/",
)

EXCLUDED_RESUME_EXACT = {"", "/"}


def find_user_by_phone(phone_raw):
    """البحث عن المستخدم برقم الجوال بصيغته الرقمية أو المحلية الموحدة."""
    from .models import User

    cleaned = (phone_raw or "").strip()
    digits = re.sub(r"\D", "", cleaned)
    if not digits:
        return None

    qs = User.objects.select_related(
        "worker_profile", "shop_profile", "institution_profile"
    )
    user = qs.filter(username=digits).first()
    if user:
        return user
    if cleaned:
        user = qs.filter(phone=cleaned).first()
        if user:
            return user
    if len(digits) >= 7:
        user = qs.filter(phone__endswith=digits[-7:]).first()
        if user:
            return user
    return None


def mark_pending_flow_cookie(
    request, user_id, step, otp_verified_for=None, otp_verified_at=None
):
    """تعيين علامة على الطلب لحفظ كوكي موقع للتقدم المعلّق في الاستجابة."""
    if request is not None and user_id:
        action = {"uid": int(user_id), "step": str(step or "")}
        if otp_verified_for is not None and otp_verified_at is not None:
            action["otp_verified_for"] = int(otp_verified_for)
            action["otp_verified_at"] = float(otp_verified_at)
        request._pending_flow_action = action


def clear_pending_flow_cookie(request):
    """تعيين علامة لحذف كوكي التقدم المعلّق عند اكتمال التدفق أو إلغائه."""
    if request is not None:
        request._pending_flow_action = "CLEAR"


def encode_pending_flow_cookie(
    user_id, step, otp_verified_for=None, otp_verified_at=None
):
    """توقيع بيانات التقدم المعلّق رقمياً لمنع التلاعب."""
    payload = {"uid": int(user_id), "step": str(step or "")}
    if otp_verified_for is not None and otp_verified_at is not None:
        payload["otp_verified_for"] = int(otp_verified_for)
        payload["otp_verified_at"] = float(otp_verified_at)
    return signing.dumps(
        payload,
        salt=PENDING_FLOW_SALT,
    )


def read_pending_flow_cookie(request):
    """قراءة والتحقق من كوكي التقدم المعلّق إن وُجد وكان صالحاً."""
    if request is None:
        return None
    raw = request.COOKIES.get(PENDING_FLOW_COOKIE)
    if not raw:
        return None
    try:
        data = signing.loads(raw, salt=PENDING_FLOW_SALT, max_age=PENDING_FLOW_MAX_AGE)
        if isinstance(data, dict) and data.get("uid"):
            res = {"uid": int(data["uid"]), "step": str(data.get("step") or "")}
            if data.get("otp_verified_for") is not None and data.get("otp_verified_at") is not None:
                res["otp_verified_for"] = int(data["otp_verified_for"])
                res["otp_verified_at"] = float(data["otp_verified_at"])
            return res
    except (signing.BadSignature, signing.SignatureExpired, ValueError, TypeError):
        return None
    return None


def sync_otp_session_from_user(request, user):
    """مزامنة حالة رمز التحقق من قاعدة البيانات إلى الجلسة الحالية."""
    if request is None or user is None:
        return
    request.session["otp_user_id"] = user.pk
    request.session["otp_phone"] = user.phone or user.username
    if user.pending_otp_code:
        request.session["otp_code"] = user.pending_otp_code
    else:
        request.session.pop("otp_code", None)
    if user.pending_otp_purpose:
        request.session["otp_purpose"] = user.pending_otp_purpose
    if user.pending_otp_expires_at:
        request.session["otp_expires_at"] = user.pending_otp_expires_at.isoformat()
    else:
        request.session.pop("otp_expires_at", None)
    if user.pending_otp_issued_at:
        request.session["otp_issued_at"] = user.pending_otp_issued_at.isoformat()
    else:
        request.session.pop("otp_issued_at", None)
    if getattr(user, "otp_delivery_method", ""):
        request.session["otp_delivery_method"] = user.otp_delivery_method
        if user.otp_delivery_method != "email":
            request.session.pop("otp_masked_email", None)


def clear_pending_session(request):
    """مسح بيانات التدفق المعلّق (OTP / تعيين كلمة المرور) من الجلسة."""
    if request is None:
        return
    for key in (
        "otp_user_id",
        "otp_phone",
        "otp_code",
        "otp_purpose",
        "otp_expires_at",
        "otp_issued_at",
        "locked_phone",
        "set_password_user_id",
        "otp_verified_for",
        "otp_verified_at",
    ):
        request.session.pop(key, None)


def resolve_pending_user(request, phone_hint=""):
    """استعادة المستخدم المعلّق من الجلسة أو الكوكي الموقّع أو رقم الهاتف."""
    from .models import User

    qs = User.objects.select_related(
        "worker_profile", "shop_profile", "institution_profile"
    )

    if request is not None:
        for session_key in ("otp_user_id", "set_password_user_id"):
            uid = request.session.get(session_key)
            if uid:
                user = qs.filter(pk=uid).first()
                if user:
                    return user

        cookie_data = read_pending_flow_cookie(request)
        if cookie_data and cookie_data.get("uid"):
            user = qs.filter(pk=cookie_data["uid"]).first()
            if user:
                return user

    if phone_hint:
        return find_user_by_phone(phone_hint)

    return None


def is_safe_resume_path(path):
    """التحقق من أن المسار المحفوظ صالح وآمن للاستئناف ولا يؤدي لصفحة مصادقة أو API."""
    if not path or not isinstance(path, str):
        return False
    if not path.startswith("/") or path.startswith("//"):
        return False
    clean_path = urlsplit(path).path
    if clean_path in EXCLUDED_RESUME_EXACT:
        return False
    for prefix in EXCLUDED_RESUME_PREFIXES:
        if clean_path.startswith(prefix):
            return False
    try:
        resolve(clean_path)
        return True
    except Resolver404:
        return False


def save_user_progress(user, step=None, url=None, onboarding_completed=None):
    """تحديث مرحلة التقدم وآخر شاشة للمستخدم فقط عند حدوث تغيير فعلي."""
    if user is None or not getattr(user, "pk", None):
        return
    update_fields = []
    if step is not None and user.auth_progress_step != step:
        user.auth_progress_step = step
        update_fields.append("auth_progress_step")
    if url is not None:
        trimmed = str(url)[:255]
        if user.last_visited_url != trimmed:
            user.last_visited_url = trimmed
            update_fields.append("last_visited_url")
    if onboarding_completed is not None and user.onboarding_completed != onboarding_completed:
        user.onboarding_completed = onboarding_completed
        update_fields.append("onboarding_completed")
    if update_fields:
        user.save(update_fields=update_fields)

