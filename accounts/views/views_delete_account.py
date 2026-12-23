import hashlib
import logging
import re
from datetime import datetime

from django.conf import settings
from django.contrib import messages
from django.contrib.auth import logout
from django.contrib.auth.decorators import login_required
from django.core.cache import cache
from django.db import connection
from django.http import HttpResponseForbidden
from django.shortcuts import redirect, render
from django.utils import timezone
from django.views.decorators.cache import never_cache
from django.views.decorators.csrf import ensure_csrf_cookie
from django.views.decorators.http import require_POST

from jobs.models import Job

from ..auth_flow import clear_pending_flow_cookie
from ..forms import DeleteAccountRequestForm
from ..models import AccountDeletionAudit, DailyOtpCounter, User, WebPushDevice
from ..services.sms_gateway import (
    extract_request_meta,
    get_clean_phone,
    get_phone_lockout_status,
)
from .views_auth import (
    _get_daily_otp_count,
    _issue_email_otp,
    _issue_otp,
    _mask_email,
)

logger = logging.getLogger(__name__)

DELETE_MARKER_MAX_AGE = 600


def _delete_marker_valid(request):
    if request.session.get("delete_account_verified") != request.user.pk:
        return False
    stamp = request.session.get("delete_account_verified_at")
    if not stamp:
        return False
    try:
        verified_at = datetime.fromisoformat(stamp)
    except ValueError:
        return False
    return (timezone.now() - verified_at).total_seconds() <= DELETE_MARKER_MAX_AGE


def _delete_user_storage_files(user):
    """حذف ملفات الهوية والسيرة الذاتية وصور الحساب من التخزين قبل حذف أي صف."""
    profile_specs = (
        ("worker_profile", ("id_image", "cv_file", "profile_picture")),
        ("shop_profile", ("id_image", "shop_image")),
        ("institution_profile", ("id_image", "institution_image")),
    )
    for attr_name, field_names in profile_specs:
        try:
            profile = getattr(user, attr_name, None)
        except Exception:
            profile = None
        if profile is None:
            continue
        for field_name in field_names:
            file_field = getattr(profile, field_name, None)
            if file_field and getattr(file_field, "name", ""):
                try:
                    file_field.delete(save=False)
                except Exception as exc:
                    logger.warning(
                        "[DeleteAccount] تعذر حذف الملف %s (%s): %s",
                        field_name,
                        file_field.name,
                        exc,
                    )


def _clear_phone_otp_records(phone):
    """مسح سجلات القفل والعدادات اليومية المرتبطة برقم الهاتف حتى يتاح للتسجيل مجدداً."""
    digits = re.sub(r"\D", "", str(phone or ""))
    clean_phone = get_clean_phone(phone or "")

    phone_variants = [val for val in {digits, clean_phone} if val]
    if phone_variants:
        DailyOtpCounter.objects.filter(phone__in=phone_variants).delete()

    if digits:
        cache.delete(f"otp_state_{digits}")

    if clean_phone:
        try:
            with connection.cursor() as cursor:
                cursor.execute(
                    "DELETE FROM otp_lockouts WHERE phone = %s;",
                    [clean_phone],
                )
        except Exception as exc:
            logger.debug("[DeleteAccount] تعذر مسح otp_lockouts: %s", exc)


@login_required
@never_cache
@ensure_csrf_cookie
def delete_account_request(request):
    """شاشة بداية حذف الحساب الذاتي: تحذير نهائي واختيار قناة إرسال رمز التحقق."""
    user = request.user
    user_email = (user.email or "").strip()
    has_email = bool(user_email)
    masked_email = _mask_email(user_email) if has_email else ""
    phone = user.phone or user.username or ""
    max_daily = getattr(settings, "OTP_MAX_DAILY_RESENDS", 3)

    if request.method == "POST":
        form = DeleteAccountRequestForm(request.POST, has_email=has_email)
        if form.is_valid():
            client_ip, session_key = extract_request_meta(request)
            lockout = get_phone_lockout_status(
                phone, client_ip=client_ip, session_key=session_key
            )
            if lockout.get("is_locked"):
                messages.error(
                    request,
                    f"التحقق مقفل مؤقتاً لرقمك ({lockout.get('tier_label') or 'لاحقاً'}). يرجى المحاولة بعد انتهاء المدة.",
                )
                return render(
                    request,
                    "accounts/delete_account_request.html",
                    {
                        "form": form,
                        "has_email": has_email,
                        "masked_email": masked_email,
                    },
                )

            if _get_daily_otp_count(phone) >= max_daily:
                messages.error(
                    request,
                    f"لقد استنفدت الحد الأقصى لطلب الرمز ({max_daily} مرات في اليوم). يرجى المحاولة غداً.",
                )
                return render(
                    request,
                    "accounts/delete_account_request.html",
                    {
                        "form": form,
                        "has_email": has_email,
                        "masked_email": masked_email,
                    },
                )

            cooldown_seconds = getattr(settings, "OTP_RESEND_COOLDOWN_SECONDS", 60)
            if (
                user.pending_otp_purpose == User.OtpPurpose.DELETE_ACCOUNT
                and user.has_active_pending_otp()
                and user.pending_otp_issued_at
            ):
                elapsed = (timezone.now() - user.pending_otp_issued_at).total_seconds()
                if elapsed < cooldown_seconds:
                    wait_sec = int(cooldown_seconds - elapsed)
                    messages.warning(
                        request,
                        f"تم إرسال رمز تحقق بالفعل — يرجى الانتظار {wait_sec} ثانية أو إدخال الرمز الحالي.",
                    )
                    return redirect("accounts:verify_otp")

            delivery_method = form.cleaned_data.get("delivery_method") or "phone"
            reason = (form.cleaned_data.get("reason") or "").strip()

            # نحفظ مسار المستخدم المسجّل قبل استدعاء محرك OTP حتى لا يفسد مساره
            prev_step = user.auth_progress_step
            prev_url = user.last_visited_url

            if has_email and delivery_method == "email":
                code = _issue_email_otp(
                    request, user, purpose=User.OtpPurpose.DELETE_ACCOUNT
                )
            else:
                code = _issue_otp(
                    request, user, purpose=User.OtpPurpose.DELETE_ACCOUNT
                )

            # استعادة مسار المستخدم المسجّل وعدم ترك كوكي المسار المعلّق
            user.auth_progress_step = prev_step
            user.last_visited_url = prev_url
            user.save(update_fields=["auth_progress_step", "last_visited_url"])
            clear_pending_flow_cookie(request)

            if has_email and delivery_method == "email" and code is False:
                messages.error(
                    request,
                    "تعذر إرسال البريد الإلكتروني حالياً — يمكنك اختيار الإرسال عبر الجوال.",
                )
                return render(
                    request,
                    "accounts/delete_account_request.html",
                    {
                        "form": form,
                        "has_email": has_email,
                        "masked_email": masked_email,
                    },
                )

            if not code:
                messages.error(
                    request,
                    f"تعذر إرسال رمز التحقق حالياً (تم بلوغ الحد اليومي {max_daily} أو أن الحساب مقفل).",
                )
                return render(
                    request,
                    "accounts/delete_account_request.html",
                    {
                        "form": form,
                        "has_email": has_email,
                        "masked_email": masked_email,
                    },
                )

            request.session["delete_account_reason"] = reason
            target_label = "بريدك الإلكتروني" if (has_email and delivery_method == "email") else "جوالك"
            messages.success(request, f"تم إرسال رمز تأكيد حذف الحساب إلى {target_label}.")
            return redirect("accounts:verify_otp")
    else:
        form = DeleteAccountRequestForm(has_email=has_email)

    return render(
        request,
        "accounts/delete_account_request.html",
        {
            "form": form,
            "has_email": has_email,
            "masked_email": masked_email,
        },
    )


@login_required
@never_cache
@ensure_csrf_cookie
def delete_account_confirm(request):
    """شاشة التأكيد النهائي بعد التحقق من رمز الـ OTP."""
    if not _delete_marker_valid(request):
        messages.error(request, "انتهت صلاحية التحقق، أعد المحاولة.")
        return redirect("accounts:delete_account_request")

    return render(
        request,
        "accounts/delete_account_confirm.html",
        {
            "channel": request.session.get("delete_account_channel", "phone"),
        },
    )


@login_required
@require_POST
@never_cache
def delete_account_execute(request):
    """تنفيذ الحذف النهائي للحساب (POST فقط + التحقق من علامة الجلسة)."""
    user = request.user
    if not _delete_marker_valid(request):
        messages.error(request, "انتهت صلاحية التحقق، أعد المحاولة.")
        return redirect("accounts:delete_account_request")

    user_pk = user.pk
    phone = user.phone or user.username or ""
    channel = request.session.get("delete_account_channel", "phone")
    if channel not in ("phone", "email"):
        channel = "phone"
    reason = (request.session.get("delete_account_reason") or "").strip()[:255]

    # 1. حذف ملف صورة الهوية وملف السيرة الذاتية والصور من التخزين قبل أي صف
    _delete_user_storage_files(user)

    # 2. حذف اشتراكات Push الخاصة به
    WebPushDevice.objects.filter(user=user).delete()

    # 3. حذف الوظائف التي نشرها
    Job.objects.filter(shop_owner=user).delete()

    # 4. حذف المستخدم (بقية العلاقات المرتبطة تُحذف بـ CASCADE)
    user.delete()

    # 5. مسح سجلات otp_lockouts والعدادات المرتبطة برقمه حتى يصير متاحاً للتسجيل مجدداً
    _clear_phone_otp_records(phone)

    # 6. تسجيل صف تدقيق واحد بدون أي بيانات شخصية أو رموز
    user_id_hash = hashlib.sha256(
        f"{settings.SECRET_KEY}:{user_pk}".encode("utf-8")
    ).hexdigest()
    AccountDeletionAudit.objects.create(
        user_id_hash=user_id_hash,
        channel=channel,
        reason=reason,
    )

    # 7. مسح علامة الجلسة وإنهاء الجلسة والتوجيه لصفحة "تم حذف حسابك"
    request.session.pop("delete_account_verified", None)
    request.session.pop("delete_account_channel", None)
    request.session.pop("delete_account_reason", None)
    logout(request)
    return redirect("accounts:account_deleted")


@never_cache
def account_deleted(request):
    """صفحة تأكيد إتمام حذف الحساب."""
    return render(request, "accounts/account_deleted.html")

