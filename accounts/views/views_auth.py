from ..models import Skill
import json
import logging
import random

logger = logging.getLogger("accounts.views")
import re
import secrets
from datetime import timedelta

from django.conf import settings
from django.contrib import messages
from django.contrib.auth import login, update_session_auth_hash
from django.contrib.admin.views.decorators import staff_member_required
from django.contrib.auth.decorators import login_required
from django.contrib.auth.views import LoginView, LogoutView
from django.core.cache import cache
from django.core.mail import send_mail
from django.db import IntegrityError, transaction
from django.db.models import Count, Q
from django.shortcuts import get_object_or_404, redirect, render
from django.http import HttpResponse, JsonResponse
from django.urls import reverse
from django.utils import timezone
from django.views.decorators.cache import never_cache
from django.views.decorators.csrf import ensure_csrf_cookie

from jobs.models import Application, Job

from ..auth_flow import (
    clear_pending_flow_cookie,
    clear_pending_session,
    find_user_by_phone,
    is_safe_resume_path,
    mark_pending_flow_cookie,
    read_pending_flow_cookie,
    resolve_pending_user,
    save_user_progress,
    sync_otp_session_from_user,
)
from ..decorators import role_required
from ..forms import (
    AcademicCompleteProfileForm,
    AcademicWorkerRegisterForm,
    ChangeUserPasswordForm,
    ForgotPasswordForm,
    InstitutionCompleteProfileForm,
    InstitutionCorrectionForm,
    InstitutionRegisterForm,
    ProfessionalCompleteProfileForm,
    ProfessionalWorkerRegisterForm,
    SetNewPasswordForm,
    ShopCompleteProfileForm,
    ShopCorrectionForm,
    ShopRegisterForm,
    UserLoginForm,
    WorkerCorrectionForm,
    WorkerLoginForm,
    get_worker_form,
)
from ..models import (
    ActivityRole,
    ActivityRoleRequest,
    HelpText,
    InstitutionProfile,
    InstitutionType,
    Notification,
    NotificationRecipient,
    PlatformDiscoverySource,
    PlatformSettings,
    Profession,
    ProfessionCategory,
    ReferralRecord,
    ShopActivity,
    ShopProfile,
    Specialization,
    SubscriptionPlan,
    User,
    UserSubscription,
    WebPushDevice,
    WorkerProfile,
)

class _GatewayCall:
    def __init__(self, name):
        self.name = name

    def __call__(self, *args, **kwargs):
        import sys
        return getattr(sys.modules["accounts.views"], self.name)(*args, **kwargs)


from ..services.sms_gateway import extract_request_meta

get_gateway_sim_info = _GatewayCall("get_gateway_sim_info")
get_phone_lockout_status = _GatewayCall("get_phone_lockout_status")
mark_sms_verified = _GatewayCall("mark_sms_verified")
record_failed_attempt = _GatewayCall("record_failed_attempt")
reset_phone_lockout = _GatewayCall("reset_phone_lockout")
send_sms_otp = _GatewayCall("send_sms_otp")

# ---------- الشاشة الرئيسية (قبل تسجيل الدخول) ----------
def csrf_failure_view(request, reason=""):
    """معالجة ودّية لفشل CSRF في صفحات الدخول بدل إظهار خطأ 403."""
    from django.views.csrf import csrf_failure as default_csrf_failure

    if "/accounts/login" in request.path:
        messages.error(request, "انتهت صلاحية الصفحة أو الجلسة، يرجى إعادة المحاولة.")
        return redirect("accounts:login")
    return default_csrf_failure(request, reason=reason)


def home(request):
    """شاشة تعريفية بالمنصة + استعادة تقدم المستخدم تلقائياً عند العودة للمتصفح."""
    if request.GET.get("clear_flow") == "1":
        clear_pending_session(request)
        clear_pending_flow_cookie(request)
    elif request.GET.get("home") != "1":
        if request.user.is_authenticated:
            return redirect(request.user.get_resume_url())

        pending_user = resolve_pending_user(request)
        if pending_user is not None and not getattr(pending_user, "is_blocked", False):
            if (
                pending_user.auth_progress_step == User.AuthProgressStep.SET_PASSWORD
                and not pending_user.pending_otp_code
                and (not pending_user.has_usable_password() or pending_user.password_reset_pending)
            ):
                request.session["set_password_user_id"] = pending_user.pk
                cookie_data = read_pending_flow_cookie(request)
                otp_v_for = None
                otp_v_at = None
                if (
                    cookie_data
                    and cookie_data.get("otp_verified_for") == pending_user.pk
                    and cookie_data.get("otp_verified_at") is not None
                ):
                    otp_v_for = cookie_data["otp_verified_for"]
                    otp_v_at = cookie_data["otp_verified_at"]
                mark_pending_flow_cookie(
                    request,
                    pending_user.pk,
                    User.AuthProgressStep.SET_PASSWORD,
                    otp_verified_for=otp_v_for,
                    otp_verified_at=otp_v_at,
                )
                return redirect("accounts:set_password")
            if pending_user.auth_progress_step == User.AuthProgressStep.VERIFY_OTP and (
                pending_user.pending_otp_code
                or get_phone_lockout_status(pending_user.phone or pending_user.username).get("is_locked")
            ):
                sync_otp_session_from_user(request, pending_user)
                mark_pending_flow_cookie(
                    request, pending_user.pk, User.AuthProgressStep.VERIFY_OTP
                )
                return redirect("accounts:verify_otp")

    stats = cache.get("home_stats")
    if stats is None:
        try:
            week_ago = timezone.now() - timedelta(days=7)
            job_agg = Job.objects.aggregate(
                total_jobs=Count("id"),
                jobs_posted_week=Count("id", filter=Q(created_at__gte=week_ago)),
                jobs_granted_week=Count("id", filter=Q(status=Job.Status.DONE, updated_at__gte=week_ago)),
            )
            stats = {
                "total_workers": User.objects.filter(role=User.Roles.WORKER).count(),
                "total_jobs": job_agg.get("total_jobs") or 0,
                "total_applications": Application.objects.count(),
                "jobs_posted_week": job_agg.get("jobs_posted_week") or 0,
                "jobs_granted_week": job_agg.get("jobs_granted_week") or 0,
            }
        except Exception:
            stats = {
                "total_workers": 0,
                "total_jobs": 0,
                "total_applications": 0,
                "jobs_posted_week": 0,
                "jobs_granted_week": 0,
            }
        cache.set("home_stats", stats, 3600) # كاش لمدة ساعة كاملة
    return render(request, "home.html", {"stats": stats})


# ---------- معالجة الإحالة وقنوات الانتشار ----------
def _process_referral_and_discovery(user, cd, source=None):
    """ربط وسيلة التعرف على المنصة وتسجيل الإحالة إن وُجدت."""
    from django.db.models import Q

    if not source:
        how_heard_val = str(cd.get("how_heard") or "").strip()
        if how_heard_val:
            if how_heard_val.isdigit():
                source = PlatformDiscoverySource.objects.filter(pk=int(how_heard_val)).first()
            if not source:
                source = PlatformDiscoverySource.objects.filter(
                    Q(name__iexact=how_heard_val) | Q(name__icontains=how_heard_val)
                ).first()

    if source and user.discovery_source_id != source.pk:
        user.discovery_source = source
        user.save(update_fields=["discovery_source"])

    ref_phone = str(cd.get("referrer_phone") or "").strip()
    ref_name = str(cd.get("referrer_name") or "").strip()
    if ref_phone:
        digits = re.sub(r"\D", "", ref_phone)
        user_phone_digits = re.sub(r"\D", "", str(user.phone or user.username or ""))
        if len(digits) >= 6 and digits != user_phone_digits:
            referrer_user = find_user_by_phone(ref_phone)
            if referrer_user is not None and referrer_user.pk != user.pk:
                ReferralRecord.objects.get_or_create(
                    referred_user=user,
                    defaults={
                        "referrer": referrer_user,
                        "referrer_phone": digits,
                        "referrer_name": ref_name or referrer_user.display_name,
                    },
                )


# ---------- التسجيل ----------
@never_cache
@ensure_csrf_cookie
def register_choice(request):
    return render(request, "accounts/register_choice.html")


def _get_editing_registration_user(request, expected_role, expected_worker_type=None):
    """جلب الحساب غير المفعّل الجاري تعديله من شاشة التحقق عبر الجلسة."""
    is_edit_req = (
        request.GET.get("edit") == "1"
        or request.POST.get("is_editing_registration") == "1"
    )
    if not is_edit_req:
        return None
    uid = request.session.get("editing_registration_user_id") or request.session.get("otp_user_id")
    if not uid:
        return None
    user = (
        User.objects.select_related("worker_profile", "shop_profile", "institution_profile")
        .filter(pk=uid, is_active=False, role=expected_role)
        .first()
    )
    if user is None:
        return None
    if expected_worker_type is not None:
        wp = getattr(user, "worker_profile", None)
        if wp is None or wp.worker_type != expected_worker_type:
            return None
    return user


def _build_edit_registration_initial(user):
    """بناء القيم الابتدائية لشاشة التسجيل من بيانات الحساب قيد التحقق."""
    from ..models import ReferralRecord

    initial = {
        "full_name": user.full_name,
        "phone": user.phone,
        "whatsapp": user.whatsapp if user.whatsapp and user.whatsapp != user.phone else "",
        "has_separate_whatsapp": bool(user.whatsapp and user.whatsapp != user.phone),
        "email": user.email,
        "gender": user.gender,
        "age": user.age,
        "notes": user.notes,
        "city": user.city,
        "how_heard": str(user.discovery_source_id) if user.discovery_source_id else "",
    }
    ref = ReferralRecord.objects.filter(referred_user=user).first()
    if ref:
        initial["referrer_phone"] = ref.referrer_phone
        initial["referrer_name"] = ref.referrer_name

    if user.role == User.Roles.WORKER:
        wp = getattr(user, "worker_profile", None)
        if wp:
            initial["worker_type"] = wp.worker_type
            if wp.worker_type == WorkerProfile.WorkerType.PROFESSIONAL:
                profs = [p.pk for p in (wp.profession, wp.profession_2, wp.profession_3) if p]
                initial["professions"] = profs
                if wp.profession and wp.profession.category_id:
                    initial["profession_category"] = wp.profession.category_id
            else:
                initial["degree"] = wp.degree
                specs = [s.pk for s in (wp.spec_main, wp.spec_second) if s]
                initial["specializations"] = specs
                if wp.spec_main and wp.spec_main.college_id:
                    initial["college"] = wp.spec_main.college_id
    elif user.role == User.Roles.SHOP_OWNER:
        sp = getattr(user, "shop_profile", None)
        if sp:
            initial.update({
                "shop_name": sp.shop_name,
                "activity": sp.activity_id,
                "address": sp.address,
                "latitude": sp.latitude,
                "longitude": sp.longitude,
            })
    elif user.role == User.Roles.INSTITUTION:
        ip = getattr(user, "institution_profile", None)
        if ip:
            initial.update({
                "institution_name": ip.institution_name,
                "institution_type": ip.institution_type_id,
                "address": ip.address,
                "latitude": ip.latitude,
                "longitude": ip.longitude,
            })
    return initial


def _resolve_discovery_source(how_heard_raw):
    how_heard_raw = str(how_heard_raw or "").strip()
    disc_source = None
    if how_heard_raw.isdigit():
        disc_source = PlatformDiscoverySource.objects.filter(pk=int(how_heard_raw)).first()
    if not disc_source and how_heard_raw:
        from django.db.models import Q
        disc_source = PlatformDiscoverySource.objects.filter(
            Q(name__iexact=how_heard_raw) | Q(name__icontains=how_heard_raw)
        ).first()
    return disc_source, how_heard_raw


@never_cache
@ensure_csrf_cookie
def _register_worker(request, worker_type_fixed):
    """نواة التسجيل المشتركة — كل نوع له مسار مستقل تماماً + تحقق OTP."""
    FormClass = get_worker_form(worker_type_fixed)
    editing_user = _get_editing_registration_user(
        request, User.Roles.WORKER, expected_worker_type=worker_type_fixed
    )
    extra_ctx = {
        "worker_type": worker_type_fixed,
        "skills": (Skill.objects.filter(is_active=True).select_related("specialization") if worker_type_fixed == "academic" else []),
        "professions": (Profession.objects.filter(is_active=True).select_related("category") if worker_type_fixed == "professional" else []),
        "specializations": (Specialization.objects.filter(is_active=True).select_related("college") if worker_type_fixed == "academic" else []),
        "is_editing_registration": editing_user is not None,
    }

    if request.method == "POST":
        if editing_user is not None:
            form = FormClass(request.POST, request.FILES, instance=editing_user, editing_user=editing_user)
        else:
            form = FormClass(request.POST, request.FILES)
            pending_user = find_user_by_phone(request.POST.get("phone", ""))
            if pending_user and not pending_user.is_active and pending_user.role == User.Roles.WORKER:
                return _resume_or_issue_register_otp(request, pending_user)

        if form.is_valid():
            cd = form.cleaned_data
            worker_type = worker_type_fixed
            username_digits = re.sub(r"\D", "", cd.get("phone", ""))
            if not username_digits:
                form.add_error("phone", "رقم الهاتف غير صالح.")
                return render(request, "accounts/register_worker.html", {"form": form, **extra_ctx})

            existing = find_user_by_phone(cd.get("phone"))
            if existing and (editing_user is None or existing.pk != editing_user.pk):
                if not existing.is_active and existing.role == User.Roles.WORKER:
                    return _resume_or_issue_register_otp(request, existing)
                form.add_error("phone", "هذا الرقم مسجل مسبقاً — سجّل الدخول برمز التحقق.")
                return render(request, "accounts/register_worker.html", {"form": form, **extra_ctx})

            old_phone = editing_user.phone if editing_user is not None else ""
            old_email = (editing_user.email or "").strip() if editing_user is not None else ""
            old_channel = (
                (editing_user.otp_delivery_method or request.session.get("otp_delivery_method") or User.OtpDeliveryMethod.PHONE).strip().lower()
                if editing_user is not None
                else ""
            )
            try:
                with transaction.atomic():
                    user = form.save(commit=False)
                    user.role = User.Roles.WORKER
                    user.username = username_digits
                    user.full_name = cd.get("full_name", "")
                    user.phone = cd.get("phone", "")
                    user.whatsapp = cd.get("whatsapp", "") or cd.get("phone", "")
                    user.email = (cd.get("email") or "").strip()
                    user.gender = cd.get("gender", "")
                    user.age = cd.get("age") or None
                    user.notes = cd.get("notes", "")
                    if editing_user is None:
                        user.city = ""
                        user.profile_completed = False
                        user.set_unusable_password()
                        user.is_active = False
                        user.registered_in_free_mode = PlatformSettings.get_settings().is_free_mode_active

                    disc_source, how_heard_raw = _resolve_discovery_source(cd.get("how_heard"))
                    user.discovery_source = disc_source
                    user.save()

                    profile_kwargs = dict(
                        worker_type=worker_type,
                        gender=cd.get("gender", ""),
                        how_heard=disc_source.name[:50] if disc_source else how_heard_raw[:50],
                        discovery_source=disc_source,
                        age=cd.get("age") or None,
                        notes=cd.get("notes", ""),
                    )
                    if worker_type == WorkerProfile.WorkerType.PROFESSIONAL:
                        ordered = cd.get("profession_objs", [])
                        profile_kwargs.update(
                            profession=ordered[0] if len(ordered) > 0 else None,
                            profession_2=ordered[1] if len(ordered) > 1 else None,
                            profession_3=ordered[2] if len(ordered) > 2 else None,
                        )
                    else:
                        specs = cd.get("spec_objs", [])
                        profile_kwargs.update(
                            degree=cd.get("degree") or "",
                            spec_main=specs[0] if len(specs) > 0 else None,
                            spec_second=specs[1] if len(specs) > 1 else None,
                        )
                    if editing_user is not None:
                        WorkerProfile.objects.update_or_create(user=user, defaults=profile_kwargs)
                    else:
                        WorkerProfile.objects.create(user=user, **profile_kwargs)
                        _process_referral_and_discovery(user, cd, source=disc_source)
                        user.apply_default_plan(worker_type)
            except IntegrityError:
                form.add_error("phone", "هذا الرقم مسجل مسبقاً — سجّل الدخول برمز التحقق.")
                return render(request, "accounts/register_worker.html", {"form": form, **extra_ctx})

            if editing_user is not None:
                messages.success(request, "تم تحديث بياناتك بنجاح.")
            return _finish_registration_otp(
                request, user, editing_user, old_phone, old_email, old_channel, account_label="حسابك"
            )
    else:
        if editing_user is not None:
            request.session["editing_registration_user_id"] = editing_user.pk
            form = FormClass(initial=_build_edit_registration_initial(editing_user), editing_user=editing_user)
        else:
            form = FormClass(initial={"worker_type": worker_type_fixed})
    return render(request, "accounts/register_worker.html", {"form": form, **extra_ctx})


# ---------- التحقق برمز الجوال (OTP) ----------
def _make_otp_code():
    """توليد رمز تحقق تشفيري عشوائي حقيقي جديد في كل مرة (random OTP)."""
    return f"{secrets.randbelow(9000) + 1000}"


def _get_daily_otp_count(phone):
    """حساب عدد مرات إرسال الرمز لرقم الجوال اليوم من قاعدة البيانات لمنع الضغط والـ Spam."""
    if not phone:
        return 0
    digits = re.sub(r"\D", "", str(phone))
    if not digits:
        return 0
    from ..models import DailyOtpCounter

    today = timezone.localdate()
    return (
        DailyOtpCounter.objects.filter(phone=digits, date=today)
        .values_list("count", flat=True)
        .first()
        or 0
    )


def _increment_daily_otp_count(phone):
    """زيادة عداد الإرسال اليومي لرقم الجوال بشكل ذري في قاعدة البيانات."""
    if not phone:
        return 0
    digits = re.sub(r"\D", "", str(phone))
    if not digits:
        return 0
    from django.db.models import F
    from ..models import DailyOtpCounter

    today = timezone.localdate()
    with transaction.atomic():
        obj, created = DailyOtpCounter.objects.select_for_update().get_or_create(
            phone=digits,
            date=today,
            defaults={"count": 1},
        )
        if not created:
            DailyOtpCounter.objects.filter(pk=obj.pk).update(
                count=F("count") + 1,
                updated_at=timezone.now(),
            )
            obj.refresh_from_db(fields=["count"])
        return obj.count


def _issue_otp(request, user, purpose="register"):
    """إصدار رمز وتخزينه في قاعدة البيانات والجلسة والكاش مع صلاحية 10 دقائق وفحص الحد اليومي وقفل الأمان."""
    if getattr(user, "is_blocked", False):
        return None
    phone = user.phone or user.username or ""
    client_ip, session_key = extract_request_meta(request)
    lockout = get_phone_lockout_status(phone, client_ip=client_ip, session_key=session_key)
    if lockout.get("is_locked"):
        return None

    max_daily = getattr(settings, "OTP_MAX_DAILY_RESENDS", 3)
    current_count = _get_daily_otp_count(phone)
    if current_count >= max_daily:
        return None

    code = _make_otp_code()
    expiry_minutes = getattr(settings, "OTP_EXPIRY_MINUTES", 10)
    now_dt = timezone.now()
    expires_at = now_dt + timedelta(minutes=expiry_minutes)

    digits = re.sub(r"\D", "", str(phone or ""))

    # حفظ الرمز وحالة التقدم في قاعدة البيانات بشكل دائم
    user.pending_otp_code = code
    user.pending_otp_purpose = purpose
    user.pending_otp_issued_at = now_dt
    user.pending_otp_expires_at = expires_at
    user.otp_delivery_method = User.OtpDeliveryMethod.PHONE
    user.auth_progress_step = User.AuthProgressStep.VERIFY_OTP
    user.last_visited_url = reverse("accounts:verify_otp")
    user.save(
        update_fields=[
            "pending_otp_code",
            "pending_otp_purpose",
            "pending_otp_issued_at",
            "pending_otp_expires_at",
            "otp_delivery_method",
            "auth_progress_step",
            "last_visited_url",
        ]
    )

    sync_otp_session_from_user(request, user)
    request.session["otp_delivery_method"] = "phone"
    request.session.pop("otp_masked_email", None)
    mark_pending_flow_cookie(request, user.pk, User.AuthProgressStep.VERIFY_OTP)

    # حفظ تقدم التحقق في الكاش كطبقة مساعدة سريعة
    if digits:
        cache.set(
            f"otp_state_{digits}",
            {
                "user_id": user.pk,
                "phone": phone,
                "code": code,
                "purpose": purpose,
                "expires_at": expires_at.isoformat(),
                "issued_at": now_dt.isoformat(),
            },
            timeout=86400,
        )

    _increment_daily_otp_count(phone)

    # إرسال الرسالة النصية فوراً إلى بوابة الرسائل (Mehnaty SMS Gateway)
    send_sms_otp(phone, code)

    return code


def _clear_otp(request):
    for key in (
        "otp_user_id",
        "otp_phone",
        "otp_code",
        "otp_purpose",
        "otp_expires_at",
        "otp_issued_at",
        "otp_delivery_method",
        "otp_masked_email",
    ):
        request.session.pop(key, None)


def _issue_register_otp(request, user, channel=None, account_label="حسابك", is_edit=False):
    """إصدار رمز تحقق التسجيل عبر البريد الإلكتروني أو الجوال حسب اختيار المستخدم."""
    selected = (channel or request.POST.get("otp_channel") or "phone").strip().lower()
    has_email = bool((user.email or "").strip())
    prefix = "" if is_edit else f"تم إنشاء {account_label} — "
    if selected == "email" and has_email:
        code = _issue_email_otp(request, user, purpose="register")
        if code is False:
            fallback_code = _issue_otp(request, user, purpose="register")
            messages.warning(
                request,
                f"{prefix}تعذر الإرسال للبريد الإلكتروني حالياً، لذلك تم إرسال رمز التحقق إلى جوالك.",
            )
            return fallback_code
        if code:
            messages.success(
                request,
                f"{prefix}أدخل رمز التحقق المرسل إلى بريدك الإلكتروني لإتمام التسجيل.",
            )
        else:
            messages.warning(
                request,
                f"{prefix}يرجى مراجعة شاشة التحقق لإتمام التسجيل.",
            )
        return code

    code = _issue_otp(request, user, purpose="register")
    if code:
        messages.success(
            request,
            f"{prefix}أدخل رمز التحقق المرسل إلى جوالك لإتمام التسجيل.",
        )
    else:
        messages.warning(
            request,
            f"{prefix}يرجى مراجعة شاشة التحقق لإتمام التسجيل.",
        )
    return code


def _finish_registration_otp(request, user, editing_user, old_phone, old_email, old_channel, account_label="حسابك"):
    """إتمام خطوة التوجيه لرمز التحقق بعد التسجيل أو تعديل البيانات مع احترام تغيير قناة التحقق."""
    request.session.pop("editing_registration_user_id", None)
    if editing_user is not None:
        selected_channel = (request.POST.get("otp_channel") or "phone").strip().lower()
        current_email = (user.email or "").strip()
        effective_channel = (
            User.OtpDeliveryMethod.EMAIL
            if (selected_channel == "email" and current_email)
            else User.OtpDeliveryMethod.PHONE
        )
        email_changed_for_email = (
            effective_channel == User.OtpDeliveryMethod.EMAIL
            and old_email != current_email
        )
        if (
            old_phone == user.phone
            and effective_channel == old_channel
            and not email_changed_for_email
        ):
            return _resume_or_issue_register_otp(request, user)
        _issue_register_otp(
            request, user, channel=effective_channel, account_label=account_label, is_edit=True
        )
        return redirect("accounts:verify_otp")
    _issue_register_otp(request, user, account_label=account_label)
    return redirect("accounts:verify_otp")


def _resume_or_issue_register_otp(request, existing):
    """استعادة رمز التحقق الفعال لحساب غير مفعّل أو إرسال رمز جديد دون إهدار الرصيد اليومي."""
    selected = (request.POST.get("otp_channel") or "").strip().lower()
    has_email = bool((existing.email or "").strip())
    current_method = (
        existing.otp_delivery_method
        or request.session.get("otp_delivery_method")
        or User.OtpDeliveryMethod.PHONE
    ).strip().lower()
    if selected == "email" and has_email:
        target_method = User.OtpDeliveryMethod.EMAIL
    elif selected == "phone":
        target_method = User.OtpDeliveryMethod.PHONE
    else:
        target_method = current_method

    if existing.has_active_pending_otp() and target_method == current_method:
        sync_otp_session_from_user(request, existing)
        mark_pending_flow_cookie(request, existing.pk, User.AuthProgressStep.VERIFY_OTP)
        channel_label = (
            "بريدك الإلكتروني"
            if request.session.get("otp_delivery_method") == "email"
            else "جوالك"
        )
        messages.info(request, f"لديك حساب غير موثّق بهذا الرقم — أدخل رمز التحقق المرسل إلى {channel_label}.")
        return redirect("accounts:verify_otp")

    if selected == "email" and has_email:
        code = _issue_email_otp(request, existing, purpose="register")
        if code is False:
            code = _issue_otp(request, existing, purpose="register")
            channel_label = "جوالك"
        else:
            channel_label = "بريدك الإلكتروني"
    else:
        code = _issue_otp(request, existing, purpose="register")
        channel_label = "جوالك"

    if code:
        messages.info(request, f"لديك حساب غير موثّق بهذا الرقم — أدخل رمز التحقق المرسل إلى {channel_label}.")
    else:
        sync_otp_session_from_user(request, existing)
        mark_pending_flow_cookie(request, existing.pk, User.AuthProgressStep.VERIFY_OTP)
        messages.warning(request, "لديك حساب غير موثّق بهذا الرقم — يرجى مراجعة شاشة التحقق.")
    return redirect("accounts:verify_otp")


def _complete_otp_verification(request, user, phone, code):
    """إتمام التحقق بالرمز والانتقال إما لشاشة تعيين كلمة المرور أو للوحة التحكم."""
    if getattr(user, "is_blocked", False):
        _clear_otp(request)
        clear_pending_flow_cookie(request)
        messages.error(request, "تعذر إتمام العملية حالياً. يرجى التواصل مع الدعم الفني.")
        return redirect("accounts:login")

    client_ip, session_key = extract_request_meta(request)
    reset_phone_lockout(phone, client_ip=client_ip, session_key=session_key)
    mark_sms_verified(phone, code)

    delivery_method = request.session.get("otp_delivery_method", "phone")
    purpose = (
        user.pending_otp_purpose
        or request.session.get("otp_purpose")
        or ("reset_password" if user.password_reset_pending else "register")
    )

    if not user.is_active:
        user.is_active = True

    user.clear_pending_otp(save=False)
    _clear_otp(request)

    digits = re.sub(r"\D", "", str(phone or user.username or ""))
    if digits:
        cache.delete(f"otp_state_{digits}")

    if purpose == User.OtpPurpose.DELETE_ACCOUNT:
        user.save(
            update_fields=[
                "is_active",
                "pending_otp_code",
                "pending_otp_purpose",
                "pending_otp_issued_at",
                "pending_otp_expires_at",
            ]
        )
        request.session["delete_account_verified"] = user.pk
        request.session["delete_account_verified_at"] = timezone.now().isoformat()
        request.session["delete_account_channel"] = delivery_method
        return redirect("accounts:delete_account_confirm")

    needs_password_screen = (
        purpose in ("register", "reset_password", "set_password")
        or not user.has_usable_password()
        or user.password_reset_pending
    )

    if needs_password_screen:
        user.auth_progress_step = User.AuthProgressStep.SET_PASSWORD
        user.last_visited_url = reverse("accounts:set_password")
        user.save(
            update_fields=[
                "is_active",
                "pending_otp_code",
                "pending_otp_purpose",
                "pending_otp_issued_at",
                "pending_otp_expires_at",
                "auth_progress_step",
                "last_visited_url",
            ]
        )
        verified_at = timezone.now().timestamp()
        request.session["otp_verified_for"] = user.pk
        request.session["otp_verified_at"] = verified_at
        request.session["set_password_user_id"] = user.pk
        mark_pending_flow_cookie(
            request,
            user.pk,
            User.AuthProgressStep.SET_PASSWORD,
            otp_verified_for=user.pk,
            otp_verified_at=verified_at,
        )
        if purpose == "register":
            verified_target = "بريدك الإلكتروني" if delivery_method == "email" else "رقم جوالك"
            messages.success(
                request,
                f"أهلاً بك يا {user.display_name}! تم تأكيد {verified_target}، يرجى الآن تعيين كلمة السر لحسابك.",
            )
        else:
            messages.success(
                request,
                f"أهلاً بك يا {user.display_name}! تم التحقق من الرمز، يمكنك الآن تعيين كلمة السر الجديدة.",
            )
        return redirect("accounts:set_password")

    user.save(
        update_fields=[
            "is_active",
            "pending_otp_code",
            "pending_otp_purpose",
            "pending_otp_issued_at",
            "pending_otp_expires_at",
        ]
    )
    login(request, user)
    clear_pending_flow_cookie(request)
    messages.success(request, f"مرحباً بك يا {user.display_name}! تم تسجيل الدخول بنجاح.")
    return redirect(user.get_resume_url())


@never_cache
@ensure_csrf_cookie
def verify_otp(request):
    """شاشة التحقق: صلاحية 10 دقائق، مهلة إعادة إرسال 60 ثانية، وقفل أمني تصاعدي عند تكرار الأخطاء (5، 10، 15 محاولة)."""
    phone_hint = (
        request.session.get("otp_phone", "")
        or request.session.get("locked_phone", "")
    )
    user = resolve_pending_user(request, phone_hint=phone_hint)

    # إذا كان المستخدم قد تجاوز مرحلة OTP وينتظر شاشة تعيين كلمة المرور، أعده إليها مباشرة
    if (
        user is not None
        and user.auth_progress_step == User.AuthProgressStep.SET_PASSWORD
        and not user.pending_otp_code
        and (not user.has_usable_password() or user.password_reset_pending)
    ):
        request.session["set_password_user_id"] = user.pk
        mark_pending_flow_cookie(request, user.pk, User.AuthProgressStep.SET_PASSWORD)
        return redirect("accounts:set_password")

    phone = ""
    if user is not None:
        phone = user.phone or user.username or phone_hint
        sync_otp_session_from_user(request, user)
        mark_pending_flow_cookie(request, user.pk, User.AuthProgressStep.VERIFY_OTP)
    elif phone_hint:
        digits = re.sub(r"\D", "", str(phone_hint))
        state = cache.get(f"otp_state_{digits}") if digits else None
        if state:
            request.session["otp_user_id"] = state["user_id"]
            request.session["otp_phone"] = state["phone"]
            request.session["otp_code"] = state["code"]
            request.session["otp_purpose"] = state["purpose"]
            request.session["otp_expires_at"] = state["expires_at"]
            if "issued_at" in state:
                request.session["otp_issued_at"] = state["issued_at"]
            user = User.objects.select_related(
                "worker_profile", "shop_profile", "institution_profile"
            ).filter(pk=state["user_id"]).first()
            phone = state["phone"]
        elif digits and get_phone_lockout_status(digits).get("is_locked"):
            phone = digits

    if not user and not phone:
        messages.error(request, "لا يوجد تحقق معلّق — أدخل رقم جوالك أولاً.")
        return redirect("accounts:login")

    dev_mode = getattr(settings, "OTP_DEV_MODE", False)
    client_ip, session_key = extract_request_meta(request)

    # فحص القفل الأمني التصاعدي
    lockout = get_phone_lockout_status(phone, client_ip=client_ip, session_key=session_key)

    remaining_seconds = 0
    if user is not None and user.pending_otp_expires_at:
        remaining_seconds = max(
            0, int((user.pending_otp_expires_at - timezone.now()).total_seconds())
        )
    else:
        expires_raw = request.session.get("otp_expires_at")
        if expires_raw:
            try:
                from datetime import datetime as _dt
                exp = _dt.fromisoformat(expires_raw)
                if timezone.is_naive(exp):
                    exp = timezone.make_aware(exp, timezone.get_current_timezone())
                remaining_seconds = max(0, int((exp - timezone.now()).total_seconds()))
            except Exception:
                remaining_seconds = 0

    # مهلة إعادة الإرسال (دقيقة واحدة = 60 ثانية)
    cooldown_seconds = getattr(settings, "OTP_RESEND_COOLDOWN_SECONDS", 60)
    resend_cooldown_remaining = 0
    if user is not None and user.pending_otp_issued_at:
        elapsed = (timezone.now() - user.pending_otp_issued_at).total_seconds()
        resend_cooldown_remaining = max(0, int(cooldown_seconds - elapsed))
    else:
        issued_raw = request.session.get("otp_issued_at")
        if issued_raw:
            try:
                from datetime import datetime as _dt
                issued_dt = _dt.fromisoformat(issued_raw)
                if timezone.is_naive(issued_dt):
                    issued_dt = timezone.make_aware(issued_dt, timezone.get_current_timezone())
                elapsed = (timezone.now() - issued_dt).total_seconds()
                resend_cooldown_remaining = max(0, int(cooldown_seconds - elapsed))
            except Exception:
                resend_cooldown_remaining = 0

    max_daily = getattr(settings, "OTP_MAX_DAILY_RESENDS", 3)
    current_count = _get_daily_otp_count(phone)
    resends_left = max(0, max_daily - current_count)

    # جلب معلومات شريحة البوابة المعتمدة للمنصة
    gateway_info = get_gateway_sim_info()

    # جلب إعدادات الدعم للتواصل
    platform_settings = PlatformSettings.get_settings()
    support_phone = platform_settings.support_phone_display if platform_settings else "771511800"
    support_wa = platform_settings.clean_whatsapp_number if platform_settings else "967771511800"
    support_telegram_url = platform_settings.telegram_url if platform_settings else ""

    expiry_minutes = getattr(settings, "OTP_EXPIRY_MINUTES", 10)
    expiry_label = f"{expiry_minutes} دقائق" if 3 <= expiry_minutes <= 10 else f"{expiry_minutes} دقيقة"

    edit_registration_url = ""
    if user is not None and not user.is_active:
        if user.role == User.Roles.WORKER:
            wp = getattr(user, "worker_profile", None)
            if wp and wp.worker_type == WorkerProfile.WorkerType.ACADEMIC:
                edit_registration_url = f"{reverse('accounts:register_academic')}?edit=1"
            else:
                edit_registration_url = f"{reverse('accounts:register_professional')}?edit=1"
        elif user.role == User.Roles.SHOP_OWNER:
            edit_registration_url = f"{reverse('accounts:register_shop')}?edit=1"
        elif user.role == User.Roles.INSTITUTION:
            edit_registration_url = f"{reverse('accounts:register_institution')}?edit=1"

    context = {
        "phone": phone,
        "edit_registration_url": edit_registration_url,
        "delivery_method": request.session.get("otp_delivery_method", "phone"),
        "masked_email": request.session.get("otp_masked_email") or (_mask_email(user.email) if user and getattr(user, "email", None) else ""),
        "sender_email": getattr(settings, "DEFAULT_FROM_EMAIL", "") or getattr(settings, "EMAIL_HOST_USER", ""),
        "remaining_seconds": remaining_seconds,
        "otp_expiry_minutes": expiry_minutes,
        "resend_cooldown_remaining": resend_cooldown_remaining,
        "resends_left": resends_left,
        "max_daily": max_daily,
        "gateway_sim": gateway_info.get("sim_number"),
        "gateway_online": gateway_info.get("online", False),
        "lockout": lockout,
        "support_phone": support_phone,
        "support_whatsapp": support_wa,
        "support_telegram_url": support_telegram_url,
    }

    if request.method == "POST":
        # إذا كان الحساب مقفلاً حالياً، نرفض المحاولة فوراً
        if lockout.get("is_locked"):
            if lockout.get("tier") == 3:
                messages.error(request, "تم قفل التحقق مؤقتاً لمدة 24 ساعة بسبب تكرار المحاولات الخاطئة (15 محاولة). يرجى المحاولة بعد انتهاء المدة.")
            elif lockout.get("tier") == 2:
                messages.error(request, f"التحقق مقفل حالياً لرقمك لمدة {lockout.get('tier_label')} (10 محاولات إجمالية). يرجى الانتظار حتى انتهاء الوقت.")
            else:
                messages.error(request, f"التحقق مقفل حالياً لرقمك لمدة {lockout.get('tier_label')} (5 محاولات متتالية). يرجى الانتظار حتى انتهاء الوقت.")
            return render(request, "accounts/verify_otp.html", context)

        code = re.sub(r"\D", "", request.POST.get("code", ""))
        expected = str(
            (user.pending_otp_code if user is not None else "")
            or request.session.get("otp_code", "")
        )

        if remaining_seconds <= 0:
            messages.error(request, f"انتهت صلاحية الرمز ({expiry_label}) — يرجى الضغط على زر إعادة إرسال الرمز أدناه.")
            return render(request, "accounts/verify_otp.html", context)

        if code and expected and (code == expected or (dev_mode and code == str(getattr(settings, "OTP_DEV_CODE", "1234")))):
            if user is not None:
                return _complete_otp_verification(request, user, phone, code)
            reset_phone_lockout(phone, client_ip=client_ip, session_key=session_key)
            mark_sms_verified(phone, code)
            _clear_otp(request)
            return redirect("accounts:login")

        # عند إدخال كود خاطئ: تسجيل المحاولة في نظام القفل الأمني التصاعدي
        fail_status = record_failed_attempt(phone, client_ip=client_ip, session_key=session_key)
        context["lockout"] = fail_status

        if fail_status.get("is_locked"):
            # تم القفل! إبطال الكود فوراً من الجلسة وقاعدة البيانات لمنع التخمين
            request.session.pop("otp_code", None)
            request.session["locked_phone"] = phone
            if user is not None:
                user.clear_pending_otp(save=True)
            tier = fail_status.get("tier", 1)
            if tier == 3:
                messages.error(request, "تم قفل التحقق مؤقتاً لمدة 24 ساعة لحماية بياناتك من التخمين. يرجى المحاولة بعد انتهاء المدة.")
            elif tier == 2:
                messages.error(request, "تم قفل شاشة التحقق مؤقتاً لمدة ساعة كاملة بسبب تكرار إدخال رمز غير صحيح.")
            else:
                messages.error(request, "تم قفل شاشة التحقق مؤقتاً لمدة 10 دقائق بسبب تكرار إدخال رمز غير صحيح (5 مرات متتالية).")
        else:
            left = fail_status.get("attempts_left", 4)
            messages.error(request, f"الرمز المدخل غير صحيح — متبقي لك {left} محاولات قبل قفل شاشة التحقق مؤقتاً.")

    return render(request, "accounts/verify_otp.html", context)


def resend_otp(request):
    """إعادة إرسال الرمز للجلسة المعلّقة (بعد انقضاء مهلة الدقيقة الواحدة وبشرط عدم وجود قفل أمني والالتزام بحد الـ 3 محاولات)."""
    if request.method != "POST":
        return redirect("accounts:verify_otp")
    phone_hint = request.session.get("otp_phone", "") or request.session.get("locked_phone", "")
    user = resolve_pending_user(request, phone_hint=phone_hint)
    if not user:
        messages.error(request, "لا يوجد تحقق معلّق.")
        return redirect("accounts:login")
    phone = user.phone or user.username or phone_hint

    # فحص القفل الأمني
    client_ip, session_key = extract_request_meta(request)
    lockout = get_phone_lockout_status(phone, client_ip=client_ip, session_key=session_key)
    if lockout.get("is_locked"):
        if lockout.get("tier") == 3:
            messages.error(request, "التحقق مقفل حالياً لمدة 24 ساعة بسبب تكرار المحاولات الخاطئة.")
        else:
            messages.error(request, f"التحقق مقفل حالياً لرقمك لمدة {lockout.get('tier_label')}.")
        return redirect("accounts:verify_otp")

    # فحص الحد الأقصى لإعادة الإرسال (3 طلبات)
    max_daily = getattr(settings, "OTP_MAX_DAILY_RESENDS", 3)
    current_count = _get_daily_otp_count(phone)
    if current_count >= max_daily:
        messages.error(request, f"لقد استنفدت الحد الأقصى لإرسال الرمز ({max_daily} من {max_daily} محاولات). لا يمكن طلب كود جديد اليوم.")
        return redirect("accounts:verify_otp")

    # فحص مهلة الدقيقة الواحدة (60 ثانية) بين طلبات الإرسال
    cooldown_seconds = getattr(settings, "OTP_RESEND_COOLDOWN_SECONDS", 60)
    if user.pending_otp_issued_at:
        elapsed = (timezone.now() - user.pending_otp_issued_at).total_seconds()
        if elapsed < cooldown_seconds:
            wait_sec = int(cooldown_seconds - elapsed)
            messages.warning(request, f"يرجى الانتظار {wait_sec} ثانية قبل إعادة إرسال الرمز.")
            return redirect("accounts:verify_otp")
    else:
        issued_raw = request.session.get("otp_issued_at")
        if issued_raw:
            try:
                from datetime import datetime as _dt
                issued_dt = _dt.fromisoformat(issued_raw)
                if timezone.is_naive(issued_dt):
                    issued_dt = timezone.make_aware(issued_dt, timezone.get_current_timezone())
                elapsed = (timezone.now() - issued_dt).total_seconds()
                if elapsed < cooldown_seconds:
                    wait_sec = int(cooldown_seconds - elapsed)
                    messages.warning(request, f"يرجى الانتظار {wait_sec} ثانية قبل إعادة إرسال الرمز.")
                    return redirect("accounts:verify_otp")
            except Exception:
                pass

    purpose = (
        user.pending_otp_purpose
        or ("reset_password" if user.password_reset_pending else None)
        or request.session.get("otp_purpose")
        or ("register" if not user.is_active else "login")
    )
    delivery_method = request.session.get("otp_delivery_method", "phone")
    use_email = delivery_method == "email" and bool((user.email or "").strip())
    if use_email:
        code = _issue_email_otp(request, user, purpose=purpose)
        if code is False:
            messages.error(request, "تعذر إرسال البريد الإلكتروني حالياً — يرجى المحاولة مرة أخرى.")
            return redirect("accounts:verify_otp")
    else:
        code = _issue_otp(request, user, purpose=purpose)

    channel_label = "بريدك الإلكتروني" if use_email else "جوالك"
    if code:
        remaining_resends = max(0, max_daily - _get_daily_otp_count(phone))
        if remaining_resends > 0:
            messages.success(request, f"تم إرسال رمز تحقق جديد إلى {channel_label}. (متبقي {remaining_resends} من {max_daily} محاولات اليوم)")
        else:
            messages.info(request, f"تم إرسال رمز تحقق جديد إلى {channel_label}. (هذه هي محاولتك الأخيرة {max_daily} من {max_daily})")
    else:
        messages.error(request, f"لقد استنفدت الحد الأقصى لإرسال الرمز ({max_daily} مرات اليوم) أو أن الحساب مقفل.")
    return redirect("accounts:verify_otp")


@never_cache
@ensure_csrf_cookie
def otp_login(request):
    """الدخول برمز التحقق: أدخل رقم الجوال → نرسل الرمز → شاشة التحقق (للعمال وأصحاب المحلات والمؤسسات)."""
    if request.method == "POST":
        raw = request.POST.get("phone", "")
        user = find_user_by_phone(raw)
        if not user or user.role not in (User.Roles.WORKER, User.Roles.SHOP_OWNER, User.Roles.INSTITUTION):
            messages.error(request, "لا يوجد حساب بهذا الرقم — أنشئ حساباً جديداً أولاً.")
            return render(request, "accounts/otp_login.html", {})
        if user.password_reset_pending:
            purpose = "reset_password"
        elif not user.is_active:
            purpose = "register"
        elif not user.has_usable_password():
            purpose = "set_password"
        else:
            purpose = "login"
        code = _issue_otp(request, user, purpose=purpose)
        if code:
            messages.success(request, "تم إرسال رمز التحقق إلى جوالك.")
        else:
            sync_otp_session_from_user(request, user)
            mark_pending_flow_cookie(request, user.pk, User.AuthProgressStep.VERIFY_OTP)
            messages.warning(request, "تعذر إرسال رمز جديد حالياً (تم بلوغ الحد اليومي أو الحساب مقفل) — يمكنك استخدام الرمز السابق إن كان سارياً.")
        return redirect("accounts:verify_otp")
    return render(request, "accounts/otp_login.html", {})


@never_cache
@ensure_csrf_cookie
def register_professional(request):
    """الدخول المستقل لفورم المهن فقط."""
    return _register_worker(request, WorkerProfile.WorkerType.PROFESSIONAL)


@never_cache
@ensure_csrf_cookie
def register_academic(request):
    """الدخول المستقل لفورم الأكاديمي فقط."""
    return _register_worker(request, WorkerProfile.WorkerType.ACADEMIC)


@never_cache
@ensure_csrf_cookie
def register_worker(request):
    """مسار قديم للتوافق — يوجّه حسب ?type= إلى المسار المستقل."""
    requested = (request.GET.get("type") or request.POST.get("worker_type") or "").strip()
    if requested == WorkerProfile.WorkerType.PROFESSIONAL:
        return _register_worker(request, WorkerProfile.WorkerType.PROFESSIONAL)
    return _register_worker(request, WorkerProfile.WorkerType.ACADEMIC)


@never_cache
@ensure_csrf_cookie
def register_shop(request):
    """تسجيل صاحب المحل — نفس دورة العامل: إنشاء حساب غير مفعّل + تحقق OTP."""
    editing_user = _get_editing_registration_user(request, User.Roles.SHOP_OWNER)
    if request.method == "POST":
        if editing_user is not None:
            form = ShopRegisterForm(request.POST, request.FILES, editing_user=editing_user)
        else:
            form = ShopRegisterForm(request.POST, request.FILES)
            pending_user = find_user_by_phone(request.POST.get("phone", ""))
            if pending_user and not pending_user.is_active and pending_user.role == User.Roles.SHOP_OWNER:
                return _resume_or_issue_register_otp(request, pending_user)
        if form.is_valid():
            cd = form.cleaned_data
            username_digits = re.sub(r"\D", "", cd.get("phone", ""))
            if not username_digits:
                form.add_error("phone", "رقم الهاتف غير صالح.")
                return render(request, "accounts/register_shop.html", {"form": form, "is_editing_registration": editing_user is not None})
            existing = find_user_by_phone(cd.get("phone"))
            if existing and (editing_user is None or existing.pk != editing_user.pk):
                if not existing.is_active and existing.role == User.Roles.SHOP_OWNER:
                    return _resume_or_issue_register_otp(request, existing)
                form.add_error("phone", "هذا الرقم مسجل مسبقاً — سجّل الدخول برمز التحقق.")
                return render(request, "accounts/register_shop.html", {"form": form, "is_editing_registration": editing_user is not None})

            old_phone = editing_user.phone if editing_user is not None else ""
            old_email = (editing_user.email or "").strip() if editing_user is not None else ""
            old_channel = (
                (editing_user.otp_delivery_method or request.session.get("otp_delivery_method") or User.OtpDeliveryMethod.PHONE).strip().lower()
                if editing_user is not None
                else ""
            )
            try:
                with transaction.atomic():
                    if editing_user is not None:
                        user = editing_user
                        user.username = username_digits
                        user.full_name = cd.get("full_name", "")
                        user.phone = cd.get("phone", "")
                        user.whatsapp = cd.get("whatsapp", "") or cd.get("phone", "")
                        user.email = (cd.get("email") or "").strip()
                        user.gender = cd.get("gender", "")
                        user.age = cd.get("age") or None
                        user.notes = cd.get("notes", "")
                        user.city = cd.get("city", "")
                        disc_source, _ = _resolve_discovery_source(cd.get("how_heard"))
                        user.discovery_source = disc_source
                        user.save()
                        ShopProfile.objects.update_or_create(
                            user=user,
                            defaults={
                                "shop_name": cd.get("shop_name", ""),
                                "activity": cd.get("activity"),
                                "address": cd.get("address", ""),
                                "latitude": cd.get("latitude"),
                                "longitude": cd.get("longitude"),
                                "notes": cd.get("notes", ""),
                            },
                        )
                    else:
                        user = User(
                            username=username_digits,
                            role=User.Roles.SHOP_OWNER,
                            full_name=cd.get("full_name", ""),
                            phone=cd.get("phone", ""),
                            whatsapp=cd.get("whatsapp", "") or cd.get("phone", ""),
                            email=(cd.get("email") or "").strip(),
                            gender=cd.get("gender", ""),
                            age=cd.get("age") or None,
                            notes=cd.get("notes", ""),
                            city=cd.get("city", ""),
                            profile_completed=False,
                            is_active=False, # يُفعَّل بعد التحقق من الرمز
                            registered_in_free_mode=PlatformSettings.get_settings().is_free_mode_active,
                        )
                        disc_source, _ = _resolve_discovery_source(cd.get("how_heard"))
                        user.discovery_source = disc_source
                        user.set_unusable_password()
                        user.save()
                        ShopProfile.objects.create(
                            user=user,
                            shop_name=cd.get("shop_name", ""),
                            activity=cd.get("activity"),
                            address=cd.get("address", ""),
                            latitude=cd.get("latitude"),
                            longitude=cd.get("longitude"),
                            notes=cd.get("notes", ""),
                        )
                        _process_referral_and_discovery(user, cd, source=disc_source)
                        user.apply_default_plan()
            except IntegrityError:
                form.add_error("phone", "هذا الرقم مسجل مسبقاً — سجّل الدخول برمز التحقق.")
                return render(request, "accounts/register_shop.html", {"form": form, "is_editing_registration": editing_user is not None})

            if editing_user is not None:
                messages.success(request, "تم تحديث بيانات محلك بنجاح.")
            return _finish_registration_otp(
                request, user, editing_user, old_phone, old_email, old_channel, account_label="حساب محلك"
            )
    else:
        if editing_user is not None:
            request.session["editing_registration_user_id"] = editing_user.pk
            form = ShopRegisterForm(initial=_build_edit_registration_initial(editing_user), editing_user=editing_user)
        else:
            form = ShopRegisterForm()
    return render(request, "accounts/register_shop.html", {"form": form, "is_editing_registration": editing_user is not None})


@never_cache
@ensure_csrf_cookie
def register_institution(request):
    """تسجيل صاحب المؤسسة التعليمية (مدرسة، معهد، جامعة، أكاديمية، مركز تدريب) مع تحقق OTP."""
    editing_user = _get_editing_registration_user(request, User.Roles.INSTITUTION)
    if request.method == "POST":
        if editing_user is not None:
            form = InstitutionRegisterForm(request.POST, request.FILES, editing_user=editing_user)
        else:
            form = InstitutionRegisterForm(request.POST, request.FILES)
            pending_user = find_user_by_phone(request.POST.get("phone", ""))
            if pending_user and not pending_user.is_active and pending_user.role == User.Roles.INSTITUTION:
                return _resume_or_issue_register_otp(request, pending_user)
        if form.is_valid():
            cd = form.cleaned_data
            username_digits = re.sub(r"\D", "", cd.get("phone", ""))
            if not username_digits:
                form.add_error("phone", "رقم الهاتف غير صالح.")
                return render(request, "accounts/register_institution.html", {"form": form, "is_editing_registration": editing_user is not None})
            existing = find_user_by_phone(cd.get("phone"))
            if existing and (editing_user is None or existing.pk != editing_user.pk):
                if not existing.is_active and existing.role == User.Roles.INSTITUTION:
                    return _resume_or_issue_register_otp(request, existing)
                form.add_error("phone", "هذا الرقم مسجل مسبقاً — سجّل الدخول برمز التحقق.")
                return render(request, "accounts/register_institution.html", {"form": form, "is_editing_registration": editing_user is not None})

            old_phone = editing_user.phone if editing_user is not None else ""
            old_email = (editing_user.email or "").strip() if editing_user is not None else ""
            old_channel = (
                (editing_user.otp_delivery_method or request.session.get("otp_delivery_method") or User.OtpDeliveryMethod.PHONE).strip().lower()
                if editing_user is not None
                else ""
            )
            try:
                with transaction.atomic():
                    if editing_user is not None:
                        user = editing_user
                        user.username = username_digits
                        user.full_name = cd.get("full_name", "")
                        user.phone = cd.get("phone", "")
                        user.whatsapp = cd.get("whatsapp", "") or cd.get("phone", "")
                        user.email = (cd.get("email") or "").strip()
                        user.gender = cd.get("gender", "")
                        user.age = cd.get("age") or None
                        user.notes = cd.get("notes", "")
                        user.city = cd.get("city", "")
                        disc_source, _ = _resolve_discovery_source(cd.get("how_heard"))
                        user.discovery_source = disc_source
                        user.save()
                        InstitutionProfile.objects.update_or_create(
                            user=user,
                            defaults={
                                "institution_name": cd.get("institution_name", ""),
                                "institution_type": cd.get("institution_type"),
                                "institution_phone": cd.get("phone", ""),
                                "manager_name": cd.get("full_name", ""),
                                "address": cd.get("address", ""),
                                "latitude": cd.get("latitude"),
                                "longitude": cd.get("longitude"),
                                "notes": cd.get("notes", ""),
                            },
                        )
                    else:
                        user = User(
                            username=username_digits,
                            role=User.Roles.INSTITUTION,
                            full_name=cd.get("full_name", ""),
                            phone=cd.get("phone", ""),
                            whatsapp=cd.get("whatsapp", "") or cd.get("phone", ""),
                            email=(cd.get("email") or "").strip(),
                            gender=cd.get("gender", ""),
                            age=cd.get("age") or None,
                            notes=cd.get("notes", ""),
                            city=cd.get("city", ""),
                            profile_completed=False,
                            is_active=False,
                            registered_in_free_mode=PlatformSettings.get_settings().is_free_mode_active,
                        )
                        disc_source, _ = _resolve_discovery_source(cd.get("how_heard"))
                        user.discovery_source = disc_source
                        user.set_unusable_password()
                        user.save()
                        InstitutionProfile.objects.create(
                            user=user,
                            institution_name=cd.get("institution_name", ""),
                            institution_type=cd.get("institution_type"),
                            institution_phone=cd.get("phone", ""),
                            manager_name=cd.get("full_name", ""),
                            address=cd.get("address", ""),
                            latitude=cd.get("latitude"),
                            longitude=cd.get("longitude"),
                            notes=cd.get("notes", ""),
                        )
                        _process_referral_and_discovery(user, cd, source=disc_source)
                        user.apply_default_plan()
            except IntegrityError:
                form.add_error("phone", "هذا الرقم مسجل مسبقاً — سجّل الدخول برمز التحقق.")
                return render(request, "accounts/register_institution.html", {"form": form, "is_editing_registration": editing_user is not None})

            if editing_user is not None:
                messages.success(request, "تم تحديث بيانات المؤسسة التعليمية بنجاح.")
            return _finish_registration_otp(
                request, user, editing_user, old_phone, old_email, old_channel, account_label="حساب المؤسسة التعليمية"
            )
    else:
        if editing_user is not None:
            request.session["editing_registration_user_id"] = editing_user.pk
            form = InstitutionRegisterForm(initial=_build_edit_registration_initial(editing_user), editing_user=editing_user)
        else:
            form = InstitutionRegisterForm()
    return render(request, "accounts/register_institution.html", {"form": form, "is_editing_registration": editing_user is not None})


@never_cache
@ensure_csrf_cookie
def login_view(request):
    """شاشة تسجيل الدخول الموحدة: تدعم الدخول بكلمة السر أو برمز التحقق من قاعدة البيانات."""
    if request.user.is_authenticated:
        return redirect(request.user.get_resume_url())

    pending_banner = None
    if request.method == "GET":
        pending_user = resolve_pending_user(request)
        if pending_user is not None and not getattr(pending_user, "is_blocked", False):
            if (
                pending_user.auth_progress_step == User.AuthProgressStep.SET_PASSWORD
                and not pending_user.pending_otp_code
                and (not pending_user.has_usable_password() or pending_user.password_reset_pending)
            ):
                request.session["set_password_user_id"] = pending_user.pk
                pending_banner = {
                    "type": "set_password",
                    "phone": pending_user.phone or pending_user.username,
                    "url": reverse("accounts:set_password"),
                    "text": "تم التحقق من رقم جوالك مسبقاً — أكمل تعيين كلمة السر لحسابك.",
                    "btn": "الانتقال إلى شاشة إنشاء كلمة المرور",
                }
            elif pending_user.has_active_pending_otp():
                sync_otp_session_from_user(request, pending_user)
                pending_banner = {
                    "type": "verify_otp",
                    "phone": pending_user.phone or pending_user.username,
                    "url": reverse("accounts:verify_otp"),
                    "text": "لديك رمز تحقق معلّق — يمكنك إدخاله في خانة كلمة السر هنا أو الانتقال لشاشة التحقق.",
                    "btn": "الانتقال إلى شاشة إدخال كود التحقق",
                }

    pending_verify_url = None

    if request.method == "POST":
        form = UserLoginForm(request.POST)
        if form.is_valid():
            blocked_candidate = (
                getattr(form, "user_cache", None)
                or getattr(form, "user_needs_verification", None)
                or getattr(form, "found_user", None)
            )
            if blocked_candidate is not None and getattr(blocked_candidate, "is_blocked", False):
                form.add_error(None, "تعذر تسجيل الدخول حالياً. يرجى التواصل مع الدعم الفني.")
                return render(
                    request,
                    "accounts/login.html",
                    {
                        "form": form,
                        "pending_banner": pending_banner,
                        "pending_verify_url": pending_verify_url,
                    },
                )

            user = getattr(form, "found_user", None)
            entered_secret = form.cleaned_data.get("password", "")

            # 1) تطابق كلمة المرور الطبيعية
            if hasattr(form, "user_cache") and form.user_cache is not None:
                user = form.user_cache
                if user.pending_otp_code or user.password_reset_pending:
                    user.clear_pending_otp(save=False)
                    user.password_reset_pending = False
                    user.save(
                        update_fields=[
                            "pending_otp_code",
                            "pending_otp_purpose",
                            "pending_otp_issued_at",
                            "pending_otp_expires_at",
                            "password_reset_pending",
                        ]
                    )
                login(request, user)
                clear_pending_flow_cookie(request)
                messages.success(request, f"مرحباً بك يا {user.display_name}! تم تسجيل الدخول بنجاح.")
                raw_next = request.POST.get("next") or request.GET.get("next") or ""
                next_url = raw_next if is_safe_resume_path(raw_next) else user.get_resume_url()
                return redirect(next_url)

            # 2) كلمة المرور صحيحة لكن الحساب غير مفعّل
            if hasattr(form, "user_needs_verification") and form.user_needs_verification is not None:
                user = form.user_needs_verification
                return _resume_or_issue_register_otp(request, user)

            # 3) لم تتطابق كلمة المرور — التحقق من قاعدة البيانات إذا كان المدخل هو رمز التحقق (OTP)
            if user is not None:
                phone_for_otp = user.phone or user.username or ""
                cleaned_code = re.sub(r"[\s\-]", "", str(entered_secret or ""))
                is_code_format = bool(re.fullmatch(r"\d{4,6}", cleaned_code))
                dev_mode = getattr(settings, "OTP_DEV_MODE", False)
                dev_code = str(getattr(settings, "OTP_DEV_CODE", "1234"))
                lockout = get_phone_lockout_status(phone_for_otp)

                if lockout.get("is_locked") and is_code_format:
                    sync_otp_session_from_user(request, user)
                    mark_pending_flow_cookie(request, user.pk, User.AuthProgressStep.VERIFY_OTP)
                    messages.error(request, "شاشة التحقق مقفلة حالياً لهذا الرقم — يرجى مراجعة التفاصيل أدناه.")
                    return redirect("accounts:verify_otp")

                # مطابقة الرمز المدخل مع رمز التحقق المخزّن في قاعدة البيانات
                if user.pending_otp_code and (
                    cleaned_code == user.pending_otp_code
                    or (dev_mode and cleaned_code == dev_code)
                ):
                    if user.pending_otp_expires_at and user.pending_otp_expires_at < timezone.now():
                        sync_otp_session_from_user(request, user)
                        mark_pending_flow_cookie(request, user.pk, User.AuthProgressStep.VERIFY_OTP)
                        expiry_mins = getattr(settings, "OTP_EXPIRY_MINUTES", 10)
                        expiry_lbl = f"{expiry_mins} دقائق" if 3 <= expiry_mins <= 10 else f"{expiry_mins} دقيقة"
                        messages.error(
                            request,
                            f"انتهت صلاحية رمز التحقق ({expiry_lbl}) — يرجى الضغط على زر إعادة إرسال الرمز أدناه.",
                        )
                        return redirect("accounts:verify_otp")
                    return _complete_otp_verification(request, user, phone_for_otp, cleaned_code)

                # 4) الرمز المدخل لا يطابق لا كلمة المرور ولا رمز التحقق
                if user.password_reset_pending:
                    # تم حذف كلمة المرور السابقة عند طلب نسيت كلمة المرور
                    if user.has_active_pending_otp():
                        if is_code_format:
                            client_ip, session_key = extract_request_meta(request)
                            fail_status = record_failed_attempt(phone_for_otp, client_ip=client_ip, session_key=session_key)
                            if fail_status.get("is_locked"):
                                user.clear_pending_otp(save=True)
                                sync_otp_session_from_user(request, user)
                                request.session["locked_phone"] = phone_for_otp
                                mark_pending_flow_cookie(request, user.pk, User.AuthProgressStep.VERIFY_OTP)
                                messages.error(request, "تم قفل شاشة التحقق مؤقتاً بسبب تكرار إدخال رمز غير صحيح.")
                                return redirect("accounts:verify_otp")
                        sync_otp_session_from_user(request, user)
                        mark_pending_flow_cookie(request, user.pk, User.AuthProgressStep.VERIFY_OTP)
                        pending_verify_url = reverse("accounts:verify_otp")
                        form.add_error(
                            None,
                            "تم طلب كود تحقق لاستعادة كلمة المرور مسبقاً وتم إلغاء كلمة المرور السابقة. يرجى إدخال كود التحقق المرسل إلى جوالك في خانة كلمة السر أو الانتقال لشاشة التحقق.",
                        )
                    else:
                        sync_otp_session_from_user(request, user)
                        mark_pending_flow_cookie(request, user.pk, User.AuthProgressStep.VERIFY_OTP)
                        pending_verify_url = reverse("accounts:verify_otp")
                        form.add_error(
                            None,
                            "تم طلب كود تحقق لاستعادة كلمة المرور مسبقاً وتم إلغاء كلمة المرور السابقة، وقد انتهت صلاحية الكود السابق. انتقل لشاشة التحقق لطلب كود جديد.",
                        )
                elif not user.has_usable_password():
                    if user.has_active_pending_otp():
                        if is_code_format:
                            client_ip, session_key = extract_request_meta(request)
                            fail_status = record_failed_attempt(phone_for_otp, client_ip=client_ip, session_key=session_key)
                            if fail_status.get("is_locked"):
                                user.clear_pending_otp(save=True)
                                sync_otp_session_from_user(request, user)
                                request.session["locked_phone"] = phone_for_otp
                                mark_pending_flow_cookie(request, user.pk, User.AuthProgressStep.VERIFY_OTP)
                                messages.error(request, "تم قفل شاشة التحقق مؤقتاً بسبب تكرار إدخال رمز غير صحيح.")
                                return redirect("accounts:verify_otp")
                        sync_otp_session_from_user(request, user)
                        mark_pending_flow_cookie(request, user.pk, User.AuthProgressStep.VERIFY_OTP)
                        pending_verify_url = reverse("accounts:verify_otp")
                        form.add_error(
                            None,
                            "تم طلب كود تحقق مسبقاً لإتمام تسجيل حسابك. أدخل كود التحقق المرسل إلى جوالك في خانة كلمة السر أو انتقل لشاشة التحقق.",
                        )
                    else:
                        purpose = "register" if not user.is_active else "set_password"
                        code = _issue_otp(request, user, purpose=purpose)
                        if code:
                            messages.info(request, "حسابك يحتاج إلى تعيين كلمة سر — تم إرسال رمز التحقق إلى جوالك للمتابعة.")
                            return redirect("accounts:verify_otp")
                        form.add_error(None, "تم استنفاد الحد الأقصى لإرسال الرمز لهذا اليوم (3 مرات) أو الحساب مقفل.")
                else:
                    if user.has_active_pending_otp() and is_code_format:
                        client_ip, session_key = extract_request_meta(request)
                        fail_status = record_failed_attempt(phone_for_otp, client_ip=client_ip, session_key=session_key)
                        if fail_status.get("is_locked"):
                            user.clear_pending_otp(save=True)
                            sync_otp_session_from_user(request, user)
                            request.session["locked_phone"] = phone_for_otp
                            mark_pending_flow_cookie(request, user.pk, User.AuthProgressStep.VERIFY_OTP)
                            messages.error(request, "تم قفل شاشة التحقق مؤقتاً بسبب تكرار إدخال رمز غير صحيح.")
                            return redirect("accounts:verify_otp")
                        sync_otp_session_from_user(request, user)
                        pending_verify_url = reverse("accounts:verify_otp")
                        form.add_error(None, "كلمة السر أو رمز التحقق المدخل غير صحيح.")
                    else:
                        form.add_error(None, "كلمة السر غير صحيحة. يرجى التأكد وإعادة المحاولة أو استعادة كلمة السر.")
    else:
        form = UserLoginForm()

    return render(
        request,
        "accounts/login.html",
        {
            "form": form,
            "pending_banner": pending_banner,
            "pending_verify_url": pending_verify_url,
        },
    )


def _mask_email(email):
    """إخفاء جزء من البريد الإلكتروني للعرض الآمن."""
    if not email or "@" not in email:
        return ""
    local, domain = email.split("@", 1)
    if len(local) <= 2:
        masked_local = local[0] + "***"
    else:
        masked_local = local[:2] + "***" + local[-1]
    return f"{masked_local}@{domain}"


def _issue_email_otp(request, user, purpose="reset_password"):
    """توليد وحفظ رمز تحقق وإرساله عبر البريد الإلكتروني المسجل للمستخدم."""
    if getattr(user, "is_blocked", False):
        return None
    target_phone = user.phone or user.username
    max_daily = getattr(settings, "OTP_MAX_DAILY_RESENDS", 3)
    if _get_daily_otp_count(target_phone) >= max_daily:
        return None

    expiry_minutes = getattr(settings, "OTP_EXPIRY_MINUTES", 10)
    code = getattr(settings, "OTP_DEV_CODE", "") if getattr(settings, "OTP_DEV_MODE", False) else ""
    if not code:
        code = _make_otp_code()

    now = timezone.now()
    expires_at = now + timedelta(minutes=expiry_minutes)

    user.pending_otp_code = code
    user.pending_otp_purpose = purpose
    user.pending_otp_issued_at = now
    user.pending_otp_expires_at = expires_at
    user.otp_delivery_method = User.OtpDeliveryMethod.EMAIL
    user.auth_progress_step = User.AuthProgressStep.VERIFY_OTP
    user.last_visited_url = reverse("accounts:verify_otp")
    user.save(
        update_fields=[
            "pending_otp_code",
            "pending_otp_purpose",
            "pending_otp_issued_at",
            "pending_otp_expires_at",
            "otp_delivery_method",
            "auth_progress_step",
            "last_visited_url",
        ]
    )
    sync_otp_session_from_user(request, user)
    request.session["otp_delivery_method"] = "email"
    request.session["otp_masked_email"] = _mask_email(user.email)
    mark_pending_flow_cookie(request, user.pk, User.AuthProgressStep.VERIFY_OTP)

    expiry_label = f"{expiry_minutes} دقائق" if 3 <= expiry_minutes <= 10 else f"{expiry_minutes} دقيقة"

    if purpose == "register":
        subject = "رمز التحقق لتأكيد حسابك - مهنتي"
        body_plain_intro = f"رمز التحقق الخاص بك لتأكيد حسابك في منصة مهنتي هو: {code}"
        body_footer = "إذا لم تقم بإنشاء حساب في منصة مهنتي، يمكنك تجاهل هذه الرسالة بأمان."
    else:
        subject = "رمز التحقق لاستعادة كلمة المرور - مهنتي"
        body_plain_intro = f"رمز التحقق الخاص بك لإعادة تعيين كلمة المرور في منصة مهنتي هو: {code}"
        body_footer = "إذا لم تقم بطلب استعادة كلمة المرور، يمكنك تجاهل هذه الرسالة بأمان؛ لن يتم إجراء أي تغيير على حسابك."

    body = (
        f"مرحباً {user.display_name}،\n\n"
        f"{body_plain_intro}\n"
        f"هذا الرمز صالح لمدة {expiry_label} فقط.\n\n"
        f"{body_footer}\n\n"
        "منصة مهنتي"
    )

    from_email = getattr(settings, "DEFAULT_FROM_EMAIL", None) or "mehnatye@gmail.com"
    google_script_url = getattr(settings, "GOOGLE_SCRIPT_EMAIL_URL", "")
    try:
        if google_script_url:
            import urllib.request
            payload = json.dumps({
                "to": user.email,
                "subject": subject,
                "body": body,
                "secret": getattr(settings, "GOOGLE_SCRIPT_EMAIL_SECRET", ""),
            }).encode("utf-8")
            req = urllib.request.Request(
                google_script_url,
                data=payload,
                headers={"Content-Type": "application/json"},
                method="POST",
            )
            with urllib.request.urlopen(req, timeout=20) as resp:
                if resp.status >= 400:
                    raise RuntimeError(f"Google Apps Script returned HTTP {resp.status}")
                raw_resp = resp.read().decode("utf-8", errors="ignore").strip()
                if raw_resp.startswith("{"):
                    parsed = json.loads(raw_resp)
                    if parsed.get("ok") is False:
                        raise RuntimeError(parsed.get("error") or "Google Apps Script error")
        else:
            send_mail(subject, body, from_email, [user.email], fail_silently=False)
    except Exception:
        logger.exception("Failed to send OTP email to user_id=%s", user.pk)
        if not getattr(settings, "OTP_DEV_MODE", False):
            return False

    _increment_daily_otp_count(target_phone)
    return code


@never_cache
@ensure_csrf_cookie
def forgot_password_view(request):
    """شاشة نسيت كلمة السر — إرسال رمز التحقق عبر البريد الإلكتروني (إن وُجد واختاره) أو عبر رقم الجوال."""
    if request.user.is_authenticated:
        return redirect("accounts:dashboard")

    show_channel_choice = False
    masked_email = ""

    if request.method == "POST":
        form = ForgotPasswordForm(request.POST)
        if form.is_valid():
            phone = form.cleaned_data["phone"]
            user = find_user_by_phone(phone)

            if not user:
                form.add_error("phone", "لا يوجد حساب مسجل برقم الجوال هذا. يرجى التأكد أو إنشاء حساب جديد.")
                return render(request, "accounts/forgot_password.html", {"form": form})

            target_phone = user.phone or phone
            client_ip, session_key = extract_request_meta(request)
            lockout = get_phone_lockout_status(target_phone, client_ip=client_ip, session_key=session_key)
            if lockout.get("is_locked"):
                messages.error(request, "التحقق مقفل حالياً لهذا الرقم — يرجى مراجعة شاشة التحقق.")
                return redirect("accounts:verify_otp")

            max_daily = getattr(settings, "OTP_MAX_DAILY_RESENDS", 3)
            current_count = _get_daily_otp_count(target_phone)
            if current_count >= max_daily:
                messages.error(request, f"لقد استنفدت الحد الأقصى لطلب الرمز ({max_daily} مرات في اليوم). يرجى المحاولة غداً أو التواصل مع الدعم.")
                return render(request, "accounts/forgot_password.html", {"form": form})

            user_email = (user.email or "").strip()
            choose_channel = request.POST.get("choose_channel") == "1"
            delivery_method = form.cleaned_data.get("delivery_method") or "phone"

            # إذا كان لدى المستخدم بريد إلكتروني مسجل ولم يختر الوسيلة بعد، نعرض له الخيار
            if user_email and not choose_channel:
                show_channel_choice = True
                masked_email = _mask_email(user_email)
                return render(
                    request,
                    "accounts/forgot_password.html",
                    {
                        "form": form,
                        "show_channel_choice": show_channel_choice,
                        "masked_email": masked_email,
                    },
                )

            # تفعيل حالة انتظار استعادة كلمة المرور مع إبقاء كلمة المرور الحالية صالحة حتى إتمام التحقق
            user.password_reset_pending = True
            user.auth_progress_step = User.AuthProgressStep.VERIFY_OTP
            user.last_visited_url = reverse("accounts:verify_otp")
            user.save(
                update_fields=[
                    "password_reset_pending",
                    "auth_progress_step",
                    "last_visited_url",
                ]
            )

            if user_email and delivery_method == "email":
                code = _issue_email_otp(request, user, purpose="reset_password")
                if code is False:
                    messages.error(request, "تعذر إرسال البريد الإلكتروني حالياً — يمكنك اختيار الإرسال عبر رقم الجوال.")
                    return render(
                        request,
                        "accounts/forgot_password.html",
                        {
                            "form": form,
                            "show_channel_choice": True,
                            "masked_email": _mask_email(user_email),
                        },
                    )
                if code:
                    messages.success(request, "تم إرسال رمز التحقق إلى بريدك الإلكتروني لإعادة تعيين كلمة السر.")
                    return redirect("accounts:verify_otp")
                messages.error(request, f"لقد استنفدت الحد الأقصى لإرسال الرمز ({max_daily} مرات في اليوم).")
            else:
                code = _issue_otp(request, user, purpose="reset_password")
                if code:
                    messages.success(request, "تم إرسال رمز التحقق إلى جوالك لإعادة تعيين كلمة السر.")
                    return redirect("accounts:verify_otp")
                else:
                    messages.error(request, f"لقد استنفدت الحد الأقصى لإرسال الرمز ({max_daily} مرات في اليوم).")
    else:
        form = ForgotPasswordForm()

    return render(
        request,
        "accounts/forgot_password.html",
        {
            "form": form,
            "show_channel_choice": show_channel_choice,
            "masked_email": masked_email,
        },
    )


@never_cache
@ensure_csrf_cookie
def set_password_view(request):
    """شاشة تعيين كلمة السر وتأكيدها بعد التحقق من رقم الجوال."""
    user = None
    cookie_data = read_pending_flow_cookie(request)
    user_id = request.session.get("set_password_user_id")
    if user_id:
        user = User.objects.select_related(
            "worker_profile", "shop_profile", "institution_profile"
        ).filter(pk=user_id).first()
    elif request.user.is_authenticated:
        user = request.user
    else:
        if cookie_data and cookie_data.get("step") == User.AuthProgressStep.SET_PASSWORD:
            candidate = User.objects.select_related(
                "worker_profile", "shop_profile", "institution_profile"
            ).filter(pk=cookie_data["uid"]).first()
            if (
                candidate is not None
                and candidate.auth_progress_step == User.AuthProgressStep.SET_PASSWORD
                and not candidate.pending_otp_code
                and (not candidate.has_usable_password() or candidate.password_reset_pending)
            ):
                user = candidate
                request.session["set_password_user_id"] = user.pk

    if user is None:
        messages.error(request, "انتهت الجلسة — يرجى تسجيل الدخول أو تأكيد رقم الجوال أولاً.")
        return redirect("accounts:login")

    if getattr(user, "is_blocked", False):
        request.session.pop("set_password_user_id", None)
        request.session.pop("otp_verified_for", None)
        request.session.pop("otp_verified_at", None)
        clear_pending_flow_cookie(request)
        messages.error(request, "تعذر إتمام العملية حالياً. يرجى التواصل مع الدعم الفني.")
        return redirect("accounts:login")

    verified_for = request.session.get("otp_verified_for")
    verified_at = request.session.get("otp_verified_at")
    if verified_for is None or verified_at is None:
        if (
            cookie_data
            and cookie_data.get("otp_verified_for") == user.pk
            and cookie_data.get("otp_verified_at") is not None
        ):
            verified_for = cookie_data.get("otp_verified_for")
            verified_at = cookie_data.get("otp_verified_at")

    if verified_for != user.pk:
        request.session.pop("set_password_user_id", None)
        request.session.pop("otp_verified_at", None)
        clear_pending_flow_cookie(request)
        messages.error(request, "يرجى التحقق من رمز الجوال أولاً قبل تعيين كلمة السر.")
        return redirect("accounts:login")

    try:
        verified_age = timezone.now().timestamp() - float(verified_at)
    except (TypeError, ValueError):
        verified_age = None
    if verified_age is None or verified_age < 0 or verified_age >= 600:
        request.session.pop("set_password_user_id", None)
        request.session.pop("otp_verified_for", None)
        request.session.pop("otp_verified_at", None)
        clear_pending_flow_cookie(request)
        messages.error(request, "انتهت صلاحية التحقق من الرمز — يرجى إعادة التحقق.")
        return redirect("accounts:login")

    if not (not user.has_usable_password() or user.password_reset_pending):
        request.session.pop("set_password_user_id", None)
        request.session.pop("otp_verified_for", None)
        request.session.pop("otp_verified_at", None)
        clear_pending_flow_cookie(request)
        messages.error(request, "لا يمكن تعيين كلمة سر جديدة لهذا الحساب حالياً.")
        return redirect("accounts:login")

    if not request.user.is_authenticated:
        mark_pending_flow_cookie(
            request,
            user.pk,
            User.AuthProgressStep.SET_PASSWORD,
            otp_verified_for=verified_for,
            otp_verified_at=verified_at,
        )

    if request.method == "POST":
        form = SetNewPasswordForm(request.POST)
        if form.is_valid():
            new_password = form.cleaned_data["password1"]
            was_reset = user.password_reset_pending
            user.set_password(new_password)
            user.password_reset_pending = False
            user.clear_pending_otp(save=False)
            if not user.is_active:
                user.is_active = True

            user.onboarding_completed = True
            next_step = User.AuthProgressStep.COMPLETED
            next_url = reverse("accounts:dashboard")

            user.auth_progress_step = next_step
            user.last_visited_url = next_url
            user.save(
                update_fields=[
                    "password",
                    "password_reset_pending",
                    "pending_otp_code",
                    "pending_otp_purpose",
                    "pending_otp_issued_at",
                    "pending_otp_expires_at",
                    "is_active",
                    "onboarding_completed",
                    "auth_progress_step",
                    "last_visited_url",
                ]
            )
            request.session.pop("set_password_user_id", None)
            request.session.pop("otp_verified_for", None)
            request.session.pop("otp_verified_at", None)
            clear_pending_flow_cookie(request)
            login(request, user)
            return redirect(next_url)
    else:
        form = SetNewPasswordForm()

    return render(request, "accounts/set_password.html", {"form": form, "user_obj": user})


@login_required
@never_cache
def change_password_view(request):
    """شاشة تغيير كلمة المرور للمستخدم المسجل من داخل المنصة."""
    user = request.user
    if request.method == "POST":
        form = ChangeUserPasswordForm(user, request.POST)
        if form.is_valid():
            new_password = form.cleaned_data["new_password1"]
            user.set_password(new_password)
            user.save(update_fields=["password"])
            update_session_auth_hash(request, user)
            messages.success(request, "تم تغيير كلمة المرور بنجاح! تم تأمين حسابك بكلمة المرور الجديدة.")
            # إشعار داخلي + Web Push عبر محرك الإشعارات الموحّد
            try:
                from .services.notifications import create_user_notification

                create_user_notification(
                    user=user,
                    title="تغيير كلمة المرور",
                    message="تم تحديث كلمة المرور لحسابك بنجاح. إذا لم تكن أنت من قام بهذا الإجراء، يرجى مراجعة الإدارة فوراً.",
                    notification_type=Notification.NotificationType.INFO,
                    source=Notification.Source.ADMIN,
                    is_system=True,
                )
            except Exception:
                pass
            return redirect("accounts:profile_detail", username=user.username)
        else:
            messages.error(request, "يرجى تصحيح الأخطاء والتأكد من مطابقة كلمة المرور وصحتها.")
    else:
        form = ChangeUserPasswordForm(user)

    context = {
        "form": form,
        "has_usable_password": user.has_usable_password(),
    }
    return render(request, "accounts/change_password.html", context)


def sitemap(request):
    pages = [
        ("home", "daily", "1.0"),
        ("jobs:subscription_plans", "weekly", "0.8"),
        ("accounts:help", "monthly", "0.5"),
        ("accounts:privacy", "yearly", "0.3"),
        ("accounts:terms", "yearly", "0.3"),
    ]
    today = timezone.now().date().isoformat()
    items = []
    for name, freq, priority in pages:
        loc = request.build_absolute_uri(reverse(name))
        items.append(
            "  <url>\n"
            f"    <loc>{loc}</loc>\n"
            f"    <lastmod>{today}</lastmod>\n"
            f"    <changefreq>{freq}</changefreq>\n"
            f"    <priority>{priority}</priority>\n"
            "  </url>"
        )
    xml = (
        '<?xml version="1.0" encoding="UTF-8"?>\n'
        '<urlset xmlns="http://www.sitemaps.org/schemas/sitemap/0.9">\n'
        + "\n".join(items)
        + "\n</urlset>\n"
    )
    return HttpResponse(xml, content_type="application/xml")


def robots(request):
    lines = [
        "User-agent: *",
        "Allow: /jobs/plans/",
        "Allow: /accounts/privacy/",
        "Allow: /accounts/terms/",
        "Allow: /accounts/help/",
        "Disallow: /jobs/",
        "Disallow: /accounts/",
        "Disallow: /admin/",
        "Disallow: /supermehnaty/",
        "",
        f"Sitemap: {request.build_absolute_uri(reverse('sitemap'))}",
    ]
    return HttpResponse("\n".join(lines), content_type="text/plain")
