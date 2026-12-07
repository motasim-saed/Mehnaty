from .models import Rating as _Rating, Skill
import json
import logging
import random

logger = logging.getLogger(__name__)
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
from django.http import JsonResponse
from django.urls import reverse
from django.utils import timezone
from django.views.decorators.cache import never_cache
from django.views.decorators.csrf import ensure_csrf_cookie

from jobs.models import Application, Job

from .auth_flow import (
    clear_pending_flow_cookie,
    clear_pending_session,
    find_user_by_phone,
    mark_pending_flow_cookie,
    read_pending_flow_cookie,
    resolve_pending_user,
    save_user_progress,
    sync_otp_session_from_user,
)
from .decorators import role_required
from .services.sms_gateway import (
    get_gateway_sim_info,
    get_phone_lockout_status,
    mark_sms_verified,
    record_failed_attempt,
    reset_phone_lockout,
    send_sms_otp,
)
from .forms import (
    AcademicCompleteProfileForm,
    AcademicWorkerRegisterForm,
    ChangeUserPasswordForm,
    ForgotPasswordForm,
    InstitutionCompleteProfileForm,
    InstitutionCorrectionForm,
    InstitutionRegisterForm,
    ProfessionalCompleteProfileForm,
    ProfessionalWorkerRegisterForm,
    RatingForm,
    SetNewPasswordForm,
    ShopCompleteProfileForm,
    ShopCorrectionForm,
    ShopRegisterForm,
    UserLoginForm,
    WorkerCorrectionForm,
    WorkerLoginForm,
    get_worker_form,
)
from .models import (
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
        if pending_user is not None:
            if (
                pending_user.auth_progress_step == User.AuthProgressStep.SET_PASSWORD
                and (not pending_user.has_usable_password() or pending_user.password_reset_pending)
            ):
                request.session["set_password_user_id"] = pending_user.pk
                mark_pending_flow_cookie(
                    request, pending_user.pk, User.AuthProgressStep.SET_PASSWORD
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
            ReferralRecord.objects.get_or_create(
                referred_user=user,
                defaults={
                    "referrer_phone": digits,
                    "referrer_name": ref_name,
                },
            )


# ---------- التسجيل ----------
@never_cache
@ensure_csrf_cookie
def register_choice(request):
    return render(request, "accounts/register_choice.html")


@never_cache
@ensure_csrf_cookie
def _register_worker(request, worker_type_fixed):
    """نواة التسجيل المشتركة — كل نوع له مسار مستقل تماماً + تحقق OTP."""
    FormClass = get_worker_form(worker_type_fixed)

    if request.method == "POST":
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
                return render(request, "accounts/register_worker.html", {"form": form, "worker_type": worker_type,             "skills": (Skill.objects.filter(is_active=True).select_related("specialization") if worker_type_fixed=="academic" else []),
            "professions": (Profession.objects.filter(is_active=True).select_related("category") if worker_type_fixed=="professional" else []),
            "specializations": (Specialization.objects.filter(is_active=True).select_related("college") if worker_type_fixed=="academic" else []),})
            existing = find_user_by_phone(cd.get("phone"))
            if existing:
                # تسجيل غير مكتمل سابقاً (لم يوثّق الرقم) — استعادة الرمز الفعال أو إرسال رمز جديد
                if not existing.is_active and existing.role == User.Roles.WORKER:
                    return _resume_or_issue_register_otp(request, existing)
                form.add_error("phone", "هذا الرقم مسجل مسبقاً — سجّل الدخول برمز التحقق.")
                return render(request, "accounts/register_worker.html", {"form": form, "worker_type": worker_type,             "skills": (Skill.objects.filter(is_active=True).select_related("specialization") if worker_type_fixed=="academic" else []),
            "professions": (Profession.objects.filter(is_active=True).select_related("category") if worker_type_fixed=="professional" else []),
            "specializations": (Specialization.objects.filter(is_active=True).select_related("college") if worker_type_fixed=="academic" else []),})
            try:
                with transaction.atomic():
                    user = form.save(commit=False)
                    user.role = User.Roles.WORKER
                    # اسم المستخدم يُولّد تلقائياً من رقم الهاتف (أرقام فقط)
                    user.username = username_digits
                    user.full_name = cd.get("full_name", "")
                    user.phone = cd.get("phone", "")
                    user.whatsapp = cd.get("whatsapp", "") or cd.get("phone", "")
                    user.email = (cd.get("email") or "").strip()
                    user.gender = cd.get("gender", "")
                    user.age = cd.get("age") or None
                    user.notes = cd.get("notes", "")
                    user.city = ""
                    user.profile_completed = False
                    # الدخول عبر رمز التحقق المرسل للجوال — لا كلمة مرور
                    user.set_unusable_password()
                    user.is_active = False # يُفعَّل بعد التحقق من الرمز
                    how_heard_raw = str(cd.get("how_heard") or "").strip()
                    disc_source = None
                    if how_heard_raw.isdigit():
                        disc_source = PlatformDiscoverySource.objects.filter(pk=int(how_heard_raw)).first()
                    if not disc_source and how_heard_raw:
                        from django.db.models import Q
                        disc_source = PlatformDiscoverySource.objects.filter(
                            Q(name__iexact=how_heard_raw) | Q(name__icontains=how_heard_raw)
                        ).first()

                    if disc_source:
                        user.discovery_source = disc_source
                    user.save()
                    profile_kwargs = dict(
                        user=user,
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
                    _profile = WorkerProfile.objects.create(**profile_kwargs)
                    _process_referral_and_discovery(user, cd, source=disc_source)
            except IntegrityError:
                form.add_error("phone", "هذا الرقم مسجل مسبقاً — سجّل الدخول برمز التحقق.")
                return render(request, "accounts/register_worker.html", {"form": form, "worker_type": worker_type,             "skills": (Skill.objects.filter(is_active=True).select_related("specialization") if worker_type_fixed=="academic" else []),
            "professions": (Profession.objects.filter(is_active=True).select_related("category") if worker_type_fixed=="professional" else []),
            "specializations": (Specialization.objects.filter(is_active=True).select_related("college") if worker_type_fixed=="academic" else []),})
            _issue_register_otp(request, user, account_label="حسابك")
            return redirect("accounts:verify_otp")
    else:
        form = FormClass(initial={"worker_type": worker_type_fixed})
    return render(request, "accounts/register_worker.html", {"form": form, "worker_type": worker_type_fixed,             "skills": (Skill.objects.filter(is_active=True).select_related("specialization") if worker_type_fixed=="academic" else []),
            "professions": (Profession.objects.filter(is_active=True).select_related("category") if worker_type_fixed=="professional" else []),
            "specializations": (Specialization.objects.filter(is_active=True).select_related("college") if worker_type_fixed=="academic" else []),})


# ---------- التحقق برمز الجوال (OTP) ----------
def _make_otp_code():
    """توليد رمز تحقق تشفيري عشوائي حقيقي جديد في كل مرة (random OTP)."""
    return f"{secrets.randbelow(9000) + 1000}"


def _get_daily_otp_count(phone):
    """حساب عدد مرات إرسال الرمز لرقم الجوال اليوم لمنع الضغط والـ Spam."""
    if not phone:
        return 0
    digits = re.sub(r"\D", "", str(phone))
    today_str = timezone.now().strftime("%Y-%m-%d")
    cache_key = f"otp_daily_{today_str}_{digits}"
    return cache.get(cache_key, 0)


def _increment_daily_otp_count(phone):
    """زيادة عداد الإرسال اليومي لرقم الجوال."""
    if not phone:
        return 0
    digits = re.sub(r"\D", "", str(phone))
    today_str = timezone.now().strftime("%Y-%m-%d")
    cache_key = f"otp_daily_{today_str}_{digits}"
    current = cache.get(cache_key, 0)
    cache.set(cache_key, current + 1, timeout=86400)
    return current + 1


def _issue_otp(request, user, purpose="register"):
    """إصدار رمز وتخزينه في قاعدة البيانات والجلسة والكاش مع صلاحية 10 دقائق وفحص الحد اليومي وقفل الأمان."""
    phone = user.phone or user.username or ""
    lockout = get_phone_lockout_status(phone)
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
    user.auth_progress_step = User.AuthProgressStep.VERIFY_OTP
    user.last_visited_url = reverse("accounts:verify_otp")
    user.save(
        update_fields=[
            "pending_otp_code",
            "pending_otp_purpose",
            "pending_otp_issued_at",
            "pending_otp_expires_at",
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


def _issue_register_otp(request, user, channel=None, account_label="حسابك"):
    """إصدار رمز تحقق التسجيل عبر البريد الإلكتروني أو الجوال حسب اختيار المستخدم."""
    selected = (channel or request.POST.get("otp_channel") or "phone").strip().lower()
    has_email = bool((user.email or "").strip())
    if selected == "email" and has_email:
        code = _issue_email_otp(request, user, purpose="register")
        if code is False:
            fallback_code = _issue_otp(request, user, purpose="register")
            messages.warning(
                request,
                f"تم إنشاء {account_label} — تعذر الإرسال للبريد الإلكتروني حالياً، لذلك تم إرسال رمز التحقق إلى جوالك.",
            )
            return fallback_code
        if code:
            messages.success(
                request,
                f"تم إنشاء {account_label} — أدخل رمز التحقق المرسل إلى بريدك الإلكتروني لإتمام التسجيل.",
            )
        else:
            messages.warning(
                request,
                f"تم إنشاء {account_label} — يرجى مراجعة شاشة التحقق لإتمام التسجيل.",
            )
        return code

    code = _issue_otp(request, user, purpose="register")
    if code:
        messages.success(
            request,
            f"تم إنشاء {account_label} — أدخل رمز التحقق المرسل إلى جوالك لإتمام التسجيل.",
        )
    else:
        messages.warning(
            request,
            f"تم إنشاء {account_label} — يرجى مراجعة شاشة التحقق لإتمام التسجيل.",
        )
    return code


def _resume_or_issue_register_otp(request, existing):
    """استعادة رمز التحقق الفعال لحساب غير مفعّل أو إرسال رمز جديد دون إهدار الرصيد اليومي."""
    selected = (request.POST.get("otp_channel") or "").strip().lower()
    has_email = bool((existing.email or "").strip())

    if existing.has_active_pending_otp():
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
    reset_phone_lockout(phone)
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
        request.session["set_password_user_id"] = user.pk
        mark_pending_flow_cookie(request, user.pk, User.AuthProgressStep.SET_PASSWORD)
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
        request.POST.get("phone")
        or request.GET.get("phone")
        or request.session.get("otp_phone", "")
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

    # فحص القفل الأمني التصاعدي
    lockout = get_phone_lockout_status(phone)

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

    context = {
        "phone": phone,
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
            if lockout.get("is_permanent") or lockout.get("tier") == 3:
                messages.error(request, "تم إيقاف التحقق لهذا الرقم نهائياً (15 محاولة خاطئة) لحماية الحساب. يرجى التواصل مع خدمة العملاء لفك الحظر.")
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
            reset_phone_lockout(phone)
            mark_sms_verified(phone, code)
            _clear_otp(request)
            return redirect("accounts:login")

        # عند إدخال كود خاطئ: تسجيل المحاولة في نظام القفل الأمني التصاعدي
        fail_status = record_failed_attempt(phone)
        context["lockout"] = fail_status

        if fail_status.get("is_locked"):
            # تم القفل! إبطال الكود فوراً من الجلسة وقاعدة البيانات لمنع التخمين
            request.session.pop("otp_code", None)
            request.session["locked_phone"] = phone
            if user is not None:
                user.clear_pending_otp(save=True)
            tier = fail_status.get("tier", 1)
            if fail_status.get("is_permanent") or tier == 3:
                messages.error(request, "تم إيقاف التحقق لهذا الحساب لحماية بياناتك من التخمين. يرجى التواصل مع خدمة العملاء لفك الحظر.")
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
    lockout = get_phone_lockout_status(phone)
    if lockout.get("is_locked"):
        if lockout.get("is_permanent") or lockout.get("tier") == 3:
            messages.error(request, "التحقق مقفل نهائياً لرقمك (15 محاولة خاطئة) — يرجى التواصل مع خدمة العملاء.")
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
    if request.method == "POST":
        form = ShopRegisterForm(request.POST, request.FILES)
        pending_user = find_user_by_phone(request.POST.get("phone", ""))
        if pending_user and not pending_user.is_active and pending_user.role == User.Roles.SHOP_OWNER:
            return _resume_or_issue_register_otp(request, pending_user)
        if form.is_valid():
            cd = form.cleaned_data
            username_digits = re.sub(r"\D", "", cd.get("phone", ""))
            if not username_digits:
                form.add_error("phone", "رقم الهاتف غير صالح.")
                return render(request, "accounts/register_shop.html", {"form": form})
            existing = find_user_by_phone(cd.get("phone"))
            if existing:
                # تسجيل غير مكتمل سابقاً (لم يوثّق الرقم) — استعادة الرمز الفعال أو إرسال رمز جديد
                if not existing.is_active and existing.role == User.Roles.SHOP_OWNER:
                    return _resume_or_issue_register_otp(request, existing)
                form.add_error("phone", "هذا الرقم مسجل مسبقاً — سجّل الدخول برمز التحقق.")
                return render(request, "accounts/register_shop.html", {"form": form})
            try:
                with transaction.atomic():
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
                        city="",
                        profile_completed=False,
                        is_active=False, # يُفعَّل بعد التحقق من الرمز
                    )
                    user.set_unusable_password()
                    user.save()
                    ShopProfile.objects.create(
                        user=user,
                        shop_name=cd.get("shop_name", ""),
                        activity=cd.get("activity"),
                        notes=cd.get("notes", ""),
                    )
                    _process_referral_and_discovery(user, cd)
            except IntegrityError:
                form.add_error("phone", "هذا الرقم مسجل مسبقاً — سجّل الدخول برمز التحقق.")
                return render(request, "accounts/register_shop.html", {"form": form})
            _issue_register_otp(request, user, account_label="حساب محلك")
            return redirect("accounts:verify_otp")
    else:
        form = ShopRegisterForm()
    return render(request, "accounts/register_shop.html", {"form": form})


@never_cache
@ensure_csrf_cookie
def register_institution(request):
    """تسجيل صاحب المؤسسة التعليمية (مدرسة، معهد، جامعة، أكاديمية، مركز تدريب) مع تحقق OTP."""
    if request.method == "POST":
        form = InstitutionRegisterForm(request.POST, request.FILES)
        pending_user = find_user_by_phone(request.POST.get("phone", ""))
        if pending_user and not pending_user.is_active and pending_user.role == User.Roles.INSTITUTION:
            return _resume_or_issue_register_otp(request, pending_user)
        if form.is_valid():
            cd = form.cleaned_data
            username_digits = re.sub(r"\D", "", cd.get("phone", ""))
            if not username_digits:
                form.add_error("phone", "رقم الهاتف غير صالح.")
                return render(request, "accounts/register_institution.html", {"form": form})
            existing = find_user_by_phone(cd.get("phone"))
            if existing:
                if not existing.is_active and existing.role == User.Roles.INSTITUTION:
                    return _resume_or_issue_register_otp(request, existing)
                form.add_error("phone", "هذا الرقم مسجل مسبقاً — سجّل الدخول برمز التحقق.")
                return render(request, "accounts/register_institution.html", {"form": form})
            try:
                with transaction.atomic():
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
                        city="",
                        profile_completed=False,
                        is_active=False,
                    )
                    user.set_unusable_password()
                    user.save()
                    InstitutionProfile.objects.create(
                        user=user,
                        institution_name=cd.get("institution_name", ""),
                        institution_type=cd.get("institution_type"),
                        institution_phone=cd.get("phone", ""),
                        manager_name=cd.get("full_name", ""),
                        notes=cd.get("notes", ""),
                    )
                    _process_referral_and_discovery(user, cd)
            except IntegrityError:
                form.add_error("phone", "هذا الرقم مسجل مسبقاً — سجّل الدخول برمز التحقق.")
                return render(request, "accounts/register_institution.html", {"form": form})
            _issue_register_otp(request, user, account_label="حساب المؤسسة التعليمية")
            return redirect("accounts:verify_otp")
    else:
        form = InstitutionRegisterForm()
    return render(request, "accounts/register_institution.html", {"form": form})


@never_cache
@ensure_csrf_cookie
def login_view(request):
    """شاشة تسجيل الدخول الموحدة: تدعم الدخول بكلمة السر أو برمز التحقق من قاعدة البيانات."""
    if request.user.is_authenticated:
        return redirect(request.user.get_resume_url())

    pending_banner = None
    if request.method == "GET":
        pending_user = resolve_pending_user(request)
        if pending_user is not None:
            if (
                pending_user.auth_progress_step == User.AuthProgressStep.SET_PASSWORD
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
                next_url = request.GET.get("next") or user.get_resume_url()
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
                            fail_status = record_failed_attempt(phone_for_otp)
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
                            fail_status = record_failed_attempt(phone_for_otp)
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
                        fail_status = record_failed_attempt(phone_for_otp)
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
    user.auth_progress_step = User.AuthProgressStep.VERIFY_OTP
    user.last_visited_url = reverse("accounts:verify_otp")
    user.save(
        update_fields=[
            "pending_otp_code",
            "pending_otp_purpose",
            "pending_otp_issued_at",
            "pending_otp_expires_at",
            "auth_progress_step",
            "last_visited_url",
        ]
    )
    sync_otp_session_from_user(request, user)
    request.session["otp_delivery_method"] = "email"
    request.session["otp_masked_email"] = _mask_email(user.email)
    mark_pending_flow_cookie(request, user.pk, User.AuthProgressStep.VERIFY_OTP)

    from django.utils.html import escape as _html_escape

    expiry_label = f"{expiry_minutes} دقائق" if 3 <= expiry_minutes <= 10 else f"{expiry_minutes} دقيقة"
    safe_name = _html_escape(user.display_name)
    safe_code = _html_escape(str(code))

    if purpose == "register":
        subject = "رمز التحقق لتأكيد حسابك — مِهنَتي"
        header_subtitle = "تأكيد إنشاء الحساب والتحقق الأمني"
        body_intro = (
            "شكراً لتسجيلك في منصة <strong>مِهنَتي</strong>. استخدم رمز التحقق التالي لتأكيد حسابك وإتمام التسجيل:"
        )
        body_plain_intro = f"رمز التحقق الخاص بك لتأكيد حسابك في منصة مِهنَتي هو: {code}"
        body_footer = "إذا لم تقم بإنشاء حساب في منصة مِهنَتي، يمكنك تجاهل هذه الرسالة بأمان."
    else:
        subject = "رمز التحقق لاستعادة كلمة المرور — مِهنَتي"
        header_subtitle = "استعادة كلمة المرور والتحقق الأمني"
        body_intro = (
            "تلقّينا طلباً لإعادة تعيين كلمة المرور الخاصة بحسابك في منصة <strong>مِهنَتي</strong>. استخدم رمز التحقق التالي لإتمام العملية:"
        )
        body_plain_intro = f"رمز التحقق الخاص بك لإعادة تعيين كلمة المرور في منصة مِهنَتي هو: {code}"
        body_footer = "إذا لم تقم بطلب استعادة كلمة المرور، يمكنك تجاهل هذه الرسالة بأمان؛ لن يتم إجراء أي تغيير على حسابك."

    body = (
        f"مرحباً {user.display_name}،\n\n"
        f"{body_plain_intro}\n"
        f"الرمز صالح لمدة {expiry_label}.\n\n"
        "إذا لم تطلب ذلك يرجى تجاهل هذه الرسالة."
    )
    html_body = f"""<!DOCTYPE html>
<html lang="ar" dir="rtl">
<head><meta charset="UTF-8"></head>
<body style="margin:0;padding:0;background-color:#f1f5f9;font-family:'Segoe UI',Tahoma,Arial,sans-serif;direction:rtl;">
  <table role="presentation" width="100%" cellspacing="0" cellpadding="0" style="background-color:#f1f5f9;padding:28px 12px;">
    <tr>
      <td align="center">
        <table role="presentation" width="100%" cellspacing="0" cellpadding="0" style="max-width:520px;background-color:#ffffff;border-radius:16px;overflow:hidden;border:1px solid #e2e8f0;box-shadow:0 8px 24px rgba(15,23,42,0.06);">
          <tr>
            <td style="background:linear-gradient(135deg,#0f172a 0%,#0284c7 100%);padding:26px 24px;text-align:center;">
              <div style="font-size:24px;font-weight:800;color:#ffffff;letter-spacing:0.5px;">مِهنَتي</div>
              <div style="font-size:13px;color:#bae6fd;margin-top:4px;">{header_subtitle}</div>
            </td>
          </tr>
          <tr>
            <td style="padding:28px 24px;text-align:right;color:#1e293b;line-height:1.8;">
              <p style="margin:0 0 12px;font-size:16px;font-weight:700;">مرحباً {safe_name}،</p>
              <p style="margin:0 0 20px;font-size:14px;color:#475569;">
                {body_intro}
              </p>
              <div style="background-color:#f8fafc;border:2px dashed #0284c7;border-radius:12px;padding:18px 14px;text-align:center;margin:0 0 20px;">
                <div style="font-size:12px;color:#64748b;margin-bottom:6px;font-weight:600;">رمز التحقق</div>
                <div dir="ltr" style="font-size:32px;font-weight:800;letter-spacing:8px;color:#0f172a;font-family:'Courier New',Courier,monospace;">{safe_code}</div>
              </div>
              <div style="background-color:#eff6ff;border-right:4px solid #0284c7;border-radius:8px;padding:10px 14px;margin:0 0 18px;font-size:13px;color:#1e3a8a;">
                ⏱️ هذا الرمز صالح لمدة <strong>{expiry_label}</strong> فقط.
              </div>
              <p style="margin:0;font-size:12.5px;color:#64748b;line-height:1.7;">
                {body_footer}
              </p>
            </td>
          </tr>
          <tr>
            <td style="background-color:#f8fafc;border-top:1px solid #e2e8f0;padding:14px 24px;text-align:center;font-size:12px;color:#94a3b8;">
              © منصة مِهنَتي — رسالة تلقائية، يرجى عدم الرد عليها.
            </td>
          </tr>
        </table>
      </td>
    </tr>
  </table>
</body>
</html>"""

    from_email = getattr(settings, "DEFAULT_FROM_EMAIL", None) or "mehnatye@gmail.com"
    google_script_url = getattr(settings, "GOOGLE_SCRIPT_EMAIL_URL", "")
    try:
        if google_script_url:
            import urllib.request
            payload = json.dumps({
                "to": user.email,
                "subject": subject,
                "body": body,
                "htmlBody": html_body,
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
            send_mail(subject, body, from_email, [user.email], fail_silently=False, html_message=html_body)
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
            lockout = get_phone_lockout_status(target_phone)
            if lockout.get("is_locked"):
                sync_otp_session_from_user(request, user)
                mark_pending_flow_cookie(request, user.pk, User.AuthProgressStep.VERIFY_OTP)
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

            # حذف كلمة المرور السابقة وتفعيل حالة انتظار استعادة كلمة المرور
            user.set_unusable_password()
            user.password_reset_pending = True
            user.auth_progress_step = User.AuthProgressStep.VERIFY_OTP
            user.last_visited_url = reverse("accounts:verify_otp")
            user.save(
                update_fields=[
                    "password",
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
                    messages.success(request, "تم إلغاء كلمة المرور السابقة وإرسال رمز التحقق إلى جوالك لإعادة تعيين كلمة السر.")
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
    user_id = request.session.get("set_password_user_id")
    if user_id:
        user = User.objects.select_related(
            "worker_profile", "shop_profile", "institution_profile"
        ).filter(pk=user_id).first()
    elif request.user.is_authenticated:
        user = request.user
    else:
        cookie_data = read_pending_flow_cookie(request)
        if cookie_data and cookie_data.get("step") == User.AuthProgressStep.SET_PASSWORD:
            candidate = User.objects.select_related(
                "worker_profile", "shop_profile", "institution_profile"
            ).filter(pk=cookie_data["uid"]).first()
            if (
                candidate is not None
                and candidate.auth_progress_step == User.AuthProgressStep.SET_PASSWORD
                and (not candidate.has_usable_password() or candidate.password_reset_pending)
            ):
                user = candidate
                request.session["set_password_user_id"] = user.pk

    if user is None:
        messages.error(request, "انتهت الجلسة — يرجى تسجيل الدخول أو تأكيد رقم الجوال أولاً.")
        return redirect("accounts:login")

    if not request.user.is_authenticated:
        mark_pending_flow_cookie(request, user.pk, User.AuthProgressStep.SET_PASSWORD)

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


@login_required
def notifications_list_view(request):
    """شاشة استعراض إشعارات المستخدم والتنبيهات الموجهة من الإدارة والمحلية بين المستخدمين."""
    user = request.user
    status_filter = request.GET.get("filter", "all")

    qs = NotificationRecipient.objects.filter(user=user, is_deleted=False).select_related("notification")

    # زيارة مركز الإشعارات = الاطلاع عليها: تُمسح التنبيهات ويختفي العداد بجانب الجرس.
    NotificationRecipient.objects.filter(user=user, is_read=False, is_deleted=False).update(
        is_read=True, read_at=timezone.now()
    )

    if status_filter == "unread":
        qs = qs.filter(is_read=False)
    elif status_filter == "jobs":
        qs = qs.filter(notification__source__in=["job", "application", "seek"])
    elif status_filter == "admin":
        qs = qs.filter(notification__source="admin")

    notifications = qs.order_by("-created_at")

    unread_count = NotificationRecipient.objects.filter(user=user, is_read=False, is_deleted=False).count()
    total_count = NotificationRecipient.objects.filter(user=user, is_deleted=False).count()
    jobs_count = NotificationRecipient.objects.filter(
        user=user, is_deleted=False, notification__source__in=["job", "application", "seek"]
    ).count()
    admin_count = NotificationRecipient.objects.filter(
        user=user, is_deleted=False, notification__source="admin"
    ).count()

    push_devices_count = WebPushDevice.objects.filter(user=user, is_active=True).count()

    context = {
        "notifications": notifications,
        "status_filter": status_filter,
        "unread_count": unread_count,
        "total_count": total_count,
        "jobs_count": jobs_count,
        "admin_count": admin_count,
        "push_subscribed": push_devices_count > 0,
        "push_devices_count": push_devices_count,
    }
    return render(request, "accounts/notifications.html", context)


@login_required
def mark_all_notifications_read(request):
    """تحديد كافة إشعارات المستخدم كمقروءة دفعة واحدة."""
    if request.method == "POST":
        NotificationRecipient.objects.filter(user=request.user, is_read=False, is_deleted=False).update(
            is_read=True, read_at=timezone.now()
        )
        messages.success(request, "تم تحديد جميع الإشعارات كمقروءة.")
    return redirect("accounts:notifications")


@login_required
def mark_notification_read(request, pk):
    """تحديد إشعار فردي كمقروء وتوجيهه للرابط إن وجد."""
    recipient = get_object_or_404(NotificationRecipient, pk=pk, user=request.user, is_deleted=False)
    recipient.mark_as_read()
    link = recipient.notification.link
    if link:
        return redirect(link)
    return redirect("accounts:notifications")


@login_required
def delete_notification(request, pk):
    """حذف إشعار فردي من حساب المستخدم (سواء محلي بين المستخدمين أو من الإدارة)."""
    recipient = get_object_or_404(NotificationRecipient, pk=pk, user=request.user)
    recipient.soft_delete()

    if request.headers.get("x-requested-with") == "XMLHttpRequest" or "application/json" in request.headers.get("Accept", ""):
        return JsonResponse({"ok": True, "message": "تم حذف الإشعار بنجاح."})

    messages.success(request, "تم حذف الإشعار من حسابك بنجاح.")
    return redirect("accounts:notifications")


@login_required
def delete_all_read_notifications(request):
    """حذف جميع الإشعارات المقروءة دفعة واحدة من حساب المستخدم."""
    if request.method == "POST":
        count = NotificationRecipient.objects.filter(
            user=request.user, is_read=True, is_deleted=False
        ).update(is_deleted=True, deleted_at=timezone.now())
        if count > 0:
            messages.success(request, f"تم حذف {count} من الإشعارات المقروءة بنجاح.")
        else:
            messages.info(request, "لا توجد إشعارات مقروءة لحذفها.")
    return redirect("accounts:notifications")


@login_required
def api_live_notifications(request):
    """واجهة JSON لجلب الإشعارات الجديدة لحظياً لعرضها كتنبيهات داخلية منبثقة ولتحديث العداد."""
    user = request.user
    since_id = request.GET.get("since_id")

    base_qs = NotificationRecipient.objects.filter(
        user=user, is_deleted=False
    ).select_related("notification")

    unread_count = base_qs.filter(is_read=False).count()

    new_items_qs = base_qs.filter(is_read=False)
    if since_id and since_id.isdigit():
        new_items_qs = new_items_qs.filter(pk__gt=int(since_id))

    new_items = []
    for item in new_items_qs.order_by("created_at")[:5]:
        n = item.notification
        new_items.append({
            "id": item.pk,
            "title": n.title,
            "message": n.message,
            "type": n.notification_type,
            "source": n.source,
            "is_system": n.is_system,
            "link": n.link or reverse("accounts:notification_mark_read", kwargs={"pk": item.pk}),
            "time": item.created_at.strftime("%I:%M %p"),
        })

    return JsonResponse({
        "ok": True,
        "unread_count": unread_count,
        "new_notifications": new_items,
    })


@login_required
def api_push_subscribe(request):
    """تسجيل اشتراك المتصفح في إشعارات الويب (Push Notifications)."""
    if request.method != "POST":
        return JsonResponse({"ok": False, "error": "POST required"}, status=405)

    try:
        body = json.loads(request.body or b"{}")
        endpoint = (body.get("endpoint") or "").strip()
        if not endpoint:
            return JsonResponse({"ok": False, "error": "No endpoint"}, status=400)

        keys = body.get("keys") or {}
        p256dh = keys.get("p256dh", "")
        auth = keys.get("auth", "")
        ua = request.META.get("HTTP_USER_AGENT", "")[:250]

        device, created = WebPushDevice.objects.update_or_create(
            endpoint=endpoint,
            defaults={
                "user": request.user,
                "p256dh": p256dh,
                "auth": auth,
                "user_agent": ua,
                "is_active": True,
            }
        )
        return JsonResponse({"ok": True, "created": created})
    except Exception as e:
        return JsonResponse({"ok": False, "error": str(e)}, status=400)


@login_required
def api_push_status(request):
    """واجهة JSON تعيد حالة اشتراك المستخدم في الإشعارات خارج المتصفح."""
    devices = WebPushDevice.objects.filter(user=request.user, is_active=True)
    return JsonResponse({
        "ok": True,
        "subscribed": devices.exists(),
        "devices_count": devices.count(),
    })


@login_required
def api_push_unsubscribe(request):
    """إلغاء الاشتراك: حذف بيانات أجهزة الإشعارات من قاعدة البيانات نهائياً."""
    if request.method != "POST":
        return JsonResponse({"ok": False, "error": "POST required"}, status=405)

    try:
        body = json.loads(request.body or b"{}")
    except (ValueError, TypeError):
        body = {}

    endpoints = body.get("endpoints") or []
    if isinstance(endpoints, str):
        endpoints = [endpoints]
    elif not isinstance(endpoints, (list, tuple)):
        endpoints = []
    if body.get("endpoint"):
        endpoints.append(body["endpoint"])

    devices = WebPushDevice.objects.filter(user=request.user)
    endpoints = [str(item).strip() for item in endpoints if str(item).strip()]
    if endpoints:
        devices = devices.filter(endpoint__in=endpoints)
    deleted, _ = devices.delete()

    return JsonResponse({"ok": True, "deleted": deleted, "reason": "manual"})


def service_worker(request):
    """خدمة ملف Service Worker لدعم إشعارات الويب خارج المتصفح (Web Push)."""
    from django.http import HttpResponse
    content = r"""
self.addEventListener('install', function (event) {
    self.skipWaiting();
});

self.addEventListener('activate', function (event) {
    event.waitUntil(self.clients.claim());
});

function readPushPayload(event) {
    var data = {
        title: 'مِهنَتي',
        body: 'لديك إشعار جديد في منصة مِهنَتي',
        url: '/accounts/notifications/',
        icon: '/static/images/mehnaty.jpg',
        badge: '/static/images/mehnaty.jpg',
        tag: ''
    };
    if (!event.data) return data;

    var parsed = null;
    try {
        parsed = event.data.json();
    } catch (e) {
        parsed = null;
    }

    if (parsed && typeof parsed === 'object') {
        data.title = parsed.title || data.title;
        // الخادم يرسل "body"، ونسخ قديمة من الـ SW كانت تقرأ "message" — ندعم الاثنين.
        data.body = parsed.body || parsed.message || data.body;
        data.url = parsed.url || data.url;
        data.icon = parsed.icon || data.icon;
        data.badge = parsed.badge || data.badge;
        data.tag = parsed.tag || '';
    } else {
        try {
            data.body = event.data.text() || data.body;
        } catch (e) {}
    }
    return data;
}

self.addEventListener('push', function (event) {
    var data = readPushPayload(event);
    var options = {
        body: data.body,
        icon: data.icon,
        badge: data.badge,
        dir: 'rtl',
        lang: 'ar',
        vibrate: [200, 100, 200],
        data: { url: data.url },
        tag: data.tag || 'mehnaty-notification',
        renotify: true,
        actions: [
            { action: 'open', title: 'فتح' },
            { action: 'close', title: 'تجاهل' }
        ]
    };
    event.waitUntil(self.registration.showNotification(data.title, options));
});

self.addEventListener('notificationclick', function (event) {
    event.notification.close();
    if (event.action === 'close') return;

    var notificationData = event.notification.data || {};
    var targetUrl = notificationData.url || '/accounts/notifications/';

    event.waitUntil(
        self.clients.matchAll({ type: 'window', includeUncontrolled: true }).then(function (clientList) {
            for (var i = 0; i < clientList.length; i++) {
                var client = clientList[i];
                if ('focus' in client) {
                    client.focus();
                    if ('navigate' in client) return client.navigate(targetUrl);
                    return;
                }
            }
            if (self.clients.openWindow) {
                return self.clients.openWindow(targetUrl);
            }
        })
    );
});
"""
    response = HttpResponse(content.strip(), content_type="application/javascript; charset=utf-8")
    response["Service-Worker-Allowed"] = "/"
    response["Cache-Control"] = "no-cache, no-store, must-revalidate"
    return response


@login_required
def academic_onboarding(request):
    """صفحة اختيار المهن مقسمة حسب الفئات — الخطوة الأولى."""
    if not request.user.is_verified() and not request.user.is_superuser:
        messages.warning(request, "لا يمكن اختيار المهن أو المهارات إلا بعد توثيق حسابك من فريق الدعم.")
        return redirect("accounts:dashboard")
    profile = getattr(request.user, "worker_profile", None)
    if not profile:
        messages.error(request, "هذه الصفحة مخصصة لحسابات الكوادر والمهنيين فقط.")
        return redirect("accounts:dashboard")

    categories = ProfessionCategory.objects.filter(is_active=True).prefetch_related("professions")
    professions = Profession.objects.filter(is_active=True).select_related("category")
    selected_professions = [p.pk for p in (profile.profession, profile.profession_2, profile.profession_3) if p]

    if request.method == "POST":
        ids = list(dict.fromkeys(request.POST.getlist("professions")))[:3]
        active = list(Profession.objects.filter(pk__in=ids, is_active=True))
        by_id = {str(p.pk): p for p in active}
        ordered = [by_id[i] for i in ids if i in by_id]
        profile.profession = ordered[0] if len(ordered) > 0 else None
        profile.profession_2 = ordered[1] if len(ordered) > 1 else None
        profile.profession_3 = ordered[2] if len(ordered) > 2 else None
        profile.save()
        save_user_progress(
            request.user,
            step=User.AuthProgressStep.ACADEMIC_ONBOARDING_SKILLS,
            url=reverse("accounts:academic_onboarding_skills"),
        )
        messages.success(request, "تم حفظ المهن بنجاح! الآن اختر مهاراتك.")
        return redirect("accounts:academic_onboarding_skills")

    save_user_progress(
        request.user,
        step=User.AuthProgressStep.ACADEMIC_ONBOARDING,
        url=request.get_full_path(),
    )

    return render(
        request,
        "accounts/academic_onboarding.html",
        {
            "profile": profile,
            "categories": categories,
            "professions": professions,
            "selected_professions": selected_professions,
        },
    )


@login_required
def academic_onboarding_skills(request):
    """صفحة اختيار المهارات — الخطوة الثانية."""
    if not request.user.is_verified() and not request.user.is_superuser:
        messages.warning(request, "لا تظهر المهارات إلا بعد اعتماد وتوثيق حسابك من فريق الدعم.")
        return redirect("accounts:dashboard")
    from .models import SkillOption

    profile = getattr(request.user, "worker_profile", None)
    if not profile:
        messages.error(request, "هذه الصفحة مخصصة لحسابات الكوادر والمهنيين فقط.")
        return redirect("accounts:dashboard")

    # ---- 1. جمع تخصصات ومهن العامل ----
    worker_specs = []
    if getattr(profile, "spec_main_id", None) and profile.spec_main:
        worker_specs.append(profile.spec_main)
    if getattr(profile, "spec_second_id", None) and profile.spec_second:
        worker_specs.append(profile.spec_second)

    worker_profs = []
    for p in (getattr(profile, "profession", None),
              getattr(profile, "profession_2", None),
              getattr(profile, "profession_3", None)):
        if p:
            worker_profs.append(p)

    # ---- 2. تجهيز الكيانات (تخصصات ثم مهن) بالترتيب ----
    entities = []
    for spec in worker_specs:
        entities.append({
            "type": "spec",
            "obj": spec,
            "name": spec.name,
            "icon": getattr(spec, "icon", None) or "🎓",
            "skills_qs": Skill.objects.filter(is_active=True, specializations=spec).exclude(code__startswith="opt_"),
        })

    for prof in worker_profs:
        entities.append({
            "type": "profession",
            "obj": prof,
            "name": prof.name,
            "icon": getattr(prof, "icon", None) or "🛠️",
            "skills_qs": Skill.objects.filter(is_active=True, professions=prof).exclude(code__startswith="opt_"),
        })

    # ---- 3. المعالجة عند الحفظ (POST) ----
    if request.method == "POST":
        submitted_skill_ids = list(
            Skill.objects.filter(
                pk__in=request.POST.getlist("skills"), is_active=True
            )
            .exclude(display_mode=Skill.DisplayMode.QUESTION)
            .values_list("pk", flat=True)
        )

        option_ids = []
        for key, vals in request.POST.lists():
            if key.startswith("skill_option_"):
                option_ids.extend(vals)

        chosen_options = []
        if option_ids:
            chosen_options = list(
                SkillOption.objects.filter(pk__in=option_ids)
                .select_related("skill")
                .order_by("order", "id")
            )

        # كل خيار مختار لمهارة نوع "سؤال" يُحفظ كمهارة مستقلة باسم (نص المهارة — الخيار)
        # أما مهارة السؤال نفسها فلا تُحفظ في حساب المستخدم أبداً (وإن لم يحدد أي خيار يتم تجاهلها)
        skill_ids = list(submitted_skill_ids)

        for opt in chosen_options:
            skill = opt.sync_separate_skill()
            if skill and skill.pk not in skill_ids:
                skill_ids.append(skill.pk)

        # حفظ إجابات المهارات (نص) للمهارات من نوع سؤال
        answers = {}
        for key, vals in request.POST.lists():
            if key.startswith("skill_option_"):
                sid = key.replace("skill_option_", "")
                labels = list(
                    SkillOption.objects.filter(pk__in=vals).values_list("label", flat=True)
                )
                if labels:
                    answers[sid] = labels
        profile.skill_answers = answers

        profile.skills.set(skill_ids)
        from django.utils import timezone
        profile.skills_last_saved_at = timezone.now()
        profile.save(update_fields=["skill_answers", "skills_last_saved_at"])
        messages.success(request, "✅ تم حفظ المهارات بنجاح!")
        action = request.POST.get("action", "save")
        if action == "view_cv":
            target_url = reverse("accounts:profile_detail", username=request.user.username)
        else:
            target_url = reverse("accounts:dashboard")
        save_user_progress(
            request.user,
            step=User.AuthProgressStep.COMPLETED,
            url=target_url,
            onboarding_completed=True,
        )
        return redirect(target_url)

    save_user_progress(
        request.user,
        step=User.AuthProgressStep.ACADEMIC_ONBOARDING_SKILLS,
        url=request.get_full_path(),
    )

    # ---- 4. بناء تسلسل الشاشات (Screens Sequence) ----
    screens = []
    seen_skill_ids = set()

    def enrich_skills(skills_list):
        for s in skills_list:
            if s.display_mode == "question":
                s.loaded_options = list(s.skill_options.all().order_by("order", "id"))
                s.options_list = [line.strip() for line in s.options.splitlines() if line.strip()] if s.options else []
        return skills_list

    for entity in entities:
        entity_skills = list(
            entity["skills_qs"]
            .prefetch_related("skill_options")
            .order_by("page_index", "name")
        )
        if not entity_skills:
            continue

        main_skills = []
        standalone_skills = []
        extra_pages_skills = {}

        for s in entity_skills:
            if s.pk in seen_skill_ids:
                continue
            if s.display_mode == "standalone":
                standalone_skills.append(s)
            elif s.page_index and s.page_index > 1:
                extra_pages_skills.setdefault(s.page_index, []).append(s)
            else:
                main_skills.append(s)

        # 1. شاشة المهارات الأساسية للتخصص / المهنة
        if main_skills:
            screens.append({
                "entity": entity,
                "title": f"مهارات تخصص: {entity['name']}" if entity["type"] == "spec" else f"مهارات مهنة: {entity['name']}",
                "subtitle": f"حدد المهارات التي تتقنها في مجال {entity['name']}.",
                "badge": f"{entity['icon']} {entity['name']}",
                "screen_type": "standard",
                "skills": enrich_skills(main_skills),
            })
            seen_skill_ids.update(s.pk for s in main_skills)

        # 2. مهارات التخصص المنفصلة (Standalone) إن وُجدت
        for s in standalone_skills:
            screens.append({
                "entity": entity,
                "title": s.name,
                "subtitle": s.question or f"مهارة منفصلة تابعة لـ {entity['name']}.",
                "badge": f"{entity['icon']} {entity['name']}",
                "screen_type": "standalone",
                "standalone_skill": s,
            })
            seen_skill_ids.add(s.pk)

        # 3. مهارات التخصص التي تم تحديدها في شاشات إضافية (page_index > 1)
        for pg_num in sorted(extra_pages_skills.keys()):
            pg_skills = extra_pages_skills[pg_num]
            screens.append({
                "entity": entity,
                "title": f"{entity['name']} — مهارات إضافية",
                "subtitle": f"حدد المهارات الإضافية المرتبطة بـ {entity['name']}.",
                "badge": f"{entity['icon']} {entity['name']}",
                "screen_type": "standard",
                "skills": enrich_skills(pg_skills),
            })
            seen_skill_ids.update(s.pk for s in pg_skills)

    # ترقيم الشاشات
    for idx, scr in enumerate(screens, start=1):
        scr["screen_index"] = idx

    selected_skills = set(profile.skills.values_list("pk", flat=True))
    selected_options = set()
    saved_answers = getattr(profile, "skill_answers", {}) or {}

    # استرجاع الخيارات المحددة سابقاً من المهارات المشتقة (opt_<id>) ومن skill_answers
    for code in profile.skills.filter(code__startswith="opt_").values_list("code", flat=True):
        raw_id = code[4:]
        if raw_id.isdigit():
            selected_options.add(int(raw_id))

    answer_skill_ids = [int(k) for k in saved_answers.keys() if str(k).isdigit() and saved_answers.get(k)]
    if answer_skill_ids:
        for o in SkillOption.objects.filter(skill_id__in=answer_skill_ids):
            labels = saved_answers.get(str(o.skill_id), [])
            if o.label in labels:
                selected_options.add(o.pk)

    return render(
        request,
        "accounts/academic_onboarding_skills.html",
        {
            "profile": profile,
            "selected_skills": selected_skills,
            "selected_options": selected_options,
            "skills_last_saved_at": profile.skills_last_saved_at,
            "screens": screens,
            "total_screens": len(screens),
        },
    )



@login_required
@login_required
def pending_applicants(request):
    """
    شاشة إدارة وفرز المتقدمين للتوثيق والاعتماد:
    مهنيين، أكاديميين، محلات تجارية، ومؤسسات تعليمية،
    مع استعراض كامل البيانات المرسلة وأزرار القبول والرفض.
    """
    from django.db.models import Q
    from .models import User

    t = request.GET.get("type", "all").strip().lower()
    if t not in ("professional", "academic", "shop", "institution"):
        t = "all"

    status_filter = request.GET.get("status", "pending").strip().lower()
    if status_filter not in ("pending", "verified", "rejected"):
        status_filter = "all" if status_filter == "all" else "pending"

    q_search = request.GET.get("q", "").strip()

    # القاعدة الأساسية للمستخدمين العاديين (استبعاد حسابات الإدارة)
    base_all = User.objects.exclude(is_staff=True, is_superuser=True)

    # فلترة الحالة
    if status_filter == "pending":
        scoped = base_all.filter(verification_status=User.VerificationStatus.PENDING)
    elif status_filter == "verified":
        scoped = base_all.filter(verification_status=User.VerificationStatus.VERIFIED)
    elif status_filter == "rejected":
        scoped = base_all.filter(verification_status=User.VerificationStatus.REJECTED)
    else:
        scoped = base_all

    # إحصائيات الحالة الشاملة
    status_counts = {
        "pending": base_all.filter(verification_status=User.VerificationStatus.PENDING).count(),
        "verified": base_all.filter(verification_status=User.VerificationStatus.VERIFIED).count(),
        "rejected": base_all.filter(verification_status=User.VerificationStatus.REJECTED).count(),
        "all": base_all.count(),
    }

    # إحصائيات الفئات حسب نطاق الحالة المحدد
    counts = {
        "all": scoped.count(),
        "professional": scoped.filter(role=User.Roles.WORKER, worker_profile__worker_type="professional").count(),
        "academic": scoped.filter(role=User.Roles.WORKER, worker_profile__worker_type="academic").count(),
        "shop": scoped.filter(role=User.Roles.SHOP_OWNER).count(),
        "institution": scoped.filter(role=User.Roles.INSTITUTION).count(),
    }

    # فلترة الفئة المحددة
    qs = scoped
    if t == "professional":
        qs = qs.filter(role=User.Roles.WORKER, worker_profile__worker_type="professional")
    elif t == "academic":
        qs = qs.filter(role=User.Roles.WORKER, worker_profile__worker_type="academic")
    elif t == "shop":
        qs = qs.filter(role=User.Roles.SHOP_OWNER)
    elif t == "institution":
        qs = qs.filter(role=User.Roles.INSTITUTION)

    # البحث بالاسم أو الهاتف أو المدينة أو المهنة أو النشاط
    if q_search:
        qs = qs.filter(
            Q(username__icontains=q_search)
            | Q(full_name__icontains=q_search)
            | Q(phone__icontains=q_search)
            | Q(whatsapp__icontains=q_search)
            | Q(city__icontains=q_search)
            | Q(worker_profile__profession__name__icontains=q_search)
            | Q(worker_profile__spec_main__name__icontains=q_search)
            | Q(shop_profile__shop_name__icontains=q_search)
            | Q(shop_profile__activity__name__icontains=q_search)
            | Q(institution_profile__institution_name__icontains=q_search)
            | Q(institution_profile__institution_type__name__icontains=q_search)
        )

    users = qs.select_related(
        "worker_profile",
        "worker_profile__profession",
        "worker_profile__profession_2",
        "worker_profile__profession_3",
        "worker_profile__spec_main",
        "worker_profile__spec_main__college",
        "worker_profile__spec_second",
        "shop_profile",
        "shop_profile__activity",
        "institution_profile",
        "institution_profile__institution_type",
    ).prefetch_related("worker_profile__skills").order_by("-date_joined")

    return render(
        request,
        "accounts/pending_applicants.html",
        {
            "users": users,
            "type": t,
            "status": status_filter,
            "q": q_search,
            "counts": counts,
            "status_counts": status_counts,
        },
    )


@login_required
def review_applicant(request, pk):
    """
    اعتماد أو رفض/إرجاع المتقدم مع إمكانية التحديث المباشر عبر AJAX.
    """
    from django.http import JsonResponse
    user = get_object_or_404(User, pk=pk)

    if request.method == "POST":
        action = request.POST.get("action")
        if action in ("approve", "accept"):
            user.mark_verified()
            msg = f"تم اعتماد وتوثيق حساب {user.display_name} بنجاح وتفعيل باقته المجانية."
            status_val = "verified"
            status_label = "موثّق ومعتمد"
        elif action == "reject":
            reason = request.POST.get("reason", "").strip() or request.POST.get("rejection_reason", "").strip()
            issue = request.POST.get("issue", "").strip() or request.POST.get("issue_field", "").strip()
            user.verification_status = User.VerificationStatus.REJECTED
            user.verification_rejection_reason = reason
            user.verification_issue_field = issue
            user.save(update_fields=[
                "verification_status",
                "verification_rejection_reason",
                "verification_issue_field",
            ])
            msg = f"تم إرجاع حساب {user.display_name} لتصحيح البيانات."
            status_val = "rejected"
            status_label = "يحتاج تصحيح بيانات"
        else:
            msg = "إجراء غير معروف."
            status_val = user.verification_status
            status_label = user.get_verification_status_display()

        if request.headers.get("x-requested-with") == "XMLHttpRequest" or request.GET.get("format") == "json":
            return JsonResponse({
                "success": True,
                "status": status_val,
                "status_label": status_label,
                "message": msg,
            })

        messages.success(request, msg)

    referer = request.META.get("HTTP_REFERER")
    if referer and "pending-applicants" in referer:
        return redirect(referer)
    return redirect("accounts:pending_applicants")

def help_page(request):
    texts = HelpText.objects.filter(is_active=True)
    return render(request, "accounts/help.html", {"texts": texts})


def terms_page(request):
    """صفحة الشروط والأحكام — متاحة للجميع دون تسجيل دخول."""
    return render(request, "accounts/terms.html")


def privacy_page(request):
    """صفحة سياسة الخصوصية — متاحة للجميع دون تسجيل دخول."""
    return render(request, "accounts/privacy.html")


@login_required
@role_required("worker")
def upload_cv(request):
    """رفع أو استبدال السيرة الذاتية — متاح دائماً لحسابات الكوادر والأكاديميين."""
    profile = getattr(request.user, "worker_profile", None)
    if not profile:
        messages.error(request, "هذه الصفحة مخصصة لحسابات الكوادر والأكاديميين فقط.")
        return redirect("accounts:dashboard")

    if request.method == "POST":
        cv = request.FILES.get("cv_file")
        if cv:
            # التحقق من نوع الملف
            allowed_types = ["application/pdf", "application/msword",
                             "application/vnd.openxmlformats-officedocument.wordprocessingml.document"]
            allowed_extensions = [".pdf", ".doc", ".docx"]
            import os
            ext = os.path.splitext(cv.name)[1].lower()
            if ext not in allowed_extensions:
                messages.error(request, "نوع الملف غير مدعوم — يُرجى رفع ملف PDF أو Word فقط.")
                return redirect("accounts:upload_cv")
            if cv.size > 5 * 1024 * 1024:  # 5MB
                messages.error(request, "حجم الملف كبير جداً — الحد الأقصى 5 ميغابايت.")
                return redirect("accounts:upload_cv")
            # حذف السيرة القديمة قبل الرفع
            if profile.cv_file:
                try:
                    import os as _os
                    if _os.path.isfile(profile.cv_file.path):
                        _os.remove(profile.cv_file.path)
                except Exception:
                    pass
            profile.cv_file = cv
            profile.save(update_fields=["cv_file"])
            messages.success(request, "✅ تم رفع سيرتك الذاتية بنجاح! ستظهر لأصحاب العمل عند مراجعة ملفك.")
        else:
            messages.error(request, "لم يتم اختيار ملف — يُرجى اختيار ملف السيرة الذاتية.")
        return redirect("accounts:profile_detail", username=request.user.username)

    return render(request, "accounts/upload_cv.html", {
        "profile": profile,
        "has_cv": bool(profile.cv_file),
    })


# للتوافقية
CustomLoginView = login_view


def _seek_role_summary(inbox):
    """ملخص أسماء الوظائف الفرعية المطلوبة في الطلبات المباشرة — بدون أي بيانات شخصية."""
    summary = {}
    for item in inbox:
        req = item["request"]
        role = getattr(req, "activity_role", None)
        activity = getattr(req, "activity", None)
        name = role.name if role else (activity.name if activity else "وظائف عامة")
        name = f"{req.track_label}: {name}"
        summary[name] = summary.get(name, 0) + 1
    return [{"name": name, "count": count} for name, count in summary.items()]


# ---------- لوحة التحكم ----------
@login_required
def dashboard(request):
    if request.user.is_staff or request.user.is_superuser:
        return redirect("admin_dashboard")

    save_user_progress(
        request.user,
        step=User.AuthProgressStep.COMPLETED,
        url=request.get_full_path(),
        onboarding_completed=True,
    )

    if request.user.is_worker():
        # لوحة العامل: بطاقة طلب وظيفة + إحصائيات + تخصصي + طلباتي الأخيرة
        from jobs.services import get_activities_for_worker, get_jobs_for_worker

        profile = getattr(request.user, "worker_profile", None)
        badge = request.user.get_subscription_badge()
        has_new_skills = False
        needs_academic_professions = False
        # لا تظهر المهن الإضافية أو المهارات للأكاديمي والمهني إلا بعد توثيق الحساب
        if profile and request.user.is_worker() and request.user.is_verified():
            from accounts.models import Skill
            from django.db.models import Q
            if profile.is_academic() and not profile.profession_id and not profile.skills.exists():
                needs_academic_professions = True
            worker_specs = []
            if getattr(profile, "spec_main_id", None):
                worker_specs.append(profile.spec_main_id)
            if getattr(profile, "spec_second_id", None):
                worker_specs.append(profile.spec_second_id)

            worker_profs = []
            for p_id in (getattr(profile, "profession_id", None),
                         getattr(profile, "profession_2_id", None),
                         getattr(profile, "profession_3_id", None)):
                if p_id:
                    worker_profs.append(p_id)

            rel_q = Q()
            if worker_specs:
                rel_q |= Q(specializations__id__in=worker_specs)
            if worker_profs:
                rel_q |= Q(professions__id__in=worker_profs)

            if worker_specs or worker_profs:
                relevant_skills = Skill.objects.filter(rel_q, is_active=True).distinct()
                selected_skills_ids = set(profile.skills.values_list("pk", flat=True))
                if profile.skills_last_saved_at:
                    # تظهر البطاقة فقط بمجرد إضافة مهارة جديدة لتخصص أو مهنة بعد آخر حفظ
                    has_new_skills = relevant_skills.filter(
                        Q(created_at__gt=profile.skills_last_saved_at) |
                        Q(updated_at__gt=profile.skills_last_saved_at)
                    ).exclude(pk__in=selected_skills_ids).exists()
                else:
                    # مستخدم لم يسبق له حفظ مهاراته مطلقاً
                    if not selected_skills_ids:
                        has_new_skills = relevant_skills.exists()
                    else:
                        has_new_skills = False
        annotated_activities = get_activities_for_worker(request.user)
        matched_activities = [a for a in annotated_activities if a["is_matched"]][:6]
        annotated_jobs = get_jobs_for_worker(request.user)
        matched_jobs = [r for r in annotated_jobs if r["is_match"]][:5]
        seek_reqs = request.user.direct_job_requests.select_related("activity", "activity_role", "target_shop", "target_institution", "target_institution_type")[:5]
        my_apps = request.user.job_applications.select_related("job")[:5]
        return render(
            request,
            "accounts/dashboard_worker.html",
            {
                "badge": badge,
                "profile": profile,
                "matched_activities": matched_activities,
                "matched_count": len(matched_activities),
                "activities_total": len(annotated_activities),
                "matched_jobs": matched_jobs,
                "matched_jobs_total": len([r for r in annotated_jobs if r["is_match"]]),
                "jobs_total": len(annotated_jobs),
                "seek_reqs": seek_reqs,
                "seek_total": request.user.direct_job_requests.count(),
                "my_apps": my_apps,
                "apps_total": request.user.job_applications.count(),
                "has_quota": request.user.has_job_application_quota(),
                "subscription_info": request.user.get_subscription_details(),
                "has_new_skills": has_new_skills,
                "needs_academic_professions": needs_academic_professions,
            },
        )
    elif request.user.role == User.Roles.INSTITUTION:
        # المؤسسة التعليمية ترى وظائفها + طلبات الباحثين الموجهة لها
        from jobs.services import get_seek_inbox_for_employer, get_available_workers_by_roles

        my_jobs = request.user.posted_jobs.select_related("activity", "activity_role", "profession_required").all()[:5]
        full_inbox = get_seek_inbox_for_employer(request.user)
        full_access = request.user.has_full_directory_access()
        subscription_info = request.user.get_subscription_details()

        role_interest, interested_total, role_breakdown = [], 0, {}
        institution = getattr(request.user, "institution_profile", None)
        if institution is not None:
            linked_roles = institution.get_activity_roles()
            role_interest, interested_total, role_breakdown = get_available_workers_by_roles(request.user, linked_roles)

        return render(
            request,
            "accounts/dashboard_institution.html",
            {
                "my_jobs": my_jobs,
                "seek_inbox_total": len(full_inbox),
                "seek_roles": _seek_role_summary(full_inbox),
                "role_interest": role_interest,
                "interested_total": interested_total,
                "role_breakdown": role_breakdown,
                "applications_total": Application.objects.filter(job__shop_owner=request.user).count(),
                "full_access": full_access,
                "subscription_info": subscription_info,
            },
        )
    else:
        # صاحب المحل: وظائفه + طلبات الباحثين عن نشاطه + العمال المنتمون لأدوار نشاطه
        from jobs.services import (
            get_seek_inbox_for_employer,
            worker_belongs_to_activity,
            get_available_workers_by_roles,
        )

        my_jobs = request.user.posted_jobs.select_related("activity", "activity_role", "profession_required").all()[:5]
        full_inbox = get_seek_inbox_for_employer(request.user)
        full_access = request.user.has_full_directory_access()
        subscription_info = request.user.get_subscription_details()

        shop_activity = None
        shop = getattr(request.user, "shop_profile", None)
        if shop is not None and shop.activity_id:
            shop_activity = ShopActivity.objects.prefetch_related("roles").filter(pk=shop.activity_id).first()

        role_interest, interested_total, role_breakdown = [], 0, {}
        if shop is not None:
            linked_roles = shop.get_activity_roles()
            role_interest, interested_total, role_breakdown = get_available_workers_by_roles(request.user, linked_roles)

        matching_workers = []
        matching_total = 0
        if shop_activity:
            all_w = WorkerProfile.objects.select_related(
                "user", "profession", "profession_2", "profession_3", "spec_main", "spec_second"
            ).filter(user__role=User.Roles.WORKER)
            matched_w = [w for w in all_w if worker_belongs_to_activity(w, shop_activity)]
            matching_total = len(matched_w)
            matching_workers = matched_w[:5]

        return render(
            request,
            "accounts/dashboard_shop.html",
            {
                "my_jobs": my_jobs,
                "seek_inbox_total": len(full_inbox),
                "seek_roles": _seek_role_summary(full_inbox),
                "role_interest": role_interest,
                "interested_total": interested_total,
                "role_breakdown": role_breakdown,
                "applications_total": Application.objects.filter(job__shop_owner=request.user).count(),
                "shop_activity": shop_activity,
                "matching_workers": matching_workers,
                "matching_workers_total": matching_total,
                "full_access": full_access,
                "subscription_info": subscription_info,
            },
        )


# ---------- القوائم: كل حساب يرى الفئة المعاكسة فقط ----------
@login_required
@role_required("worker")
def shop_list(request):
    """العامل يرى قائمة المحلات والمؤسسات التعليمية."""
    shops = ShopProfile.objects.select_related("user").all()
    institutions = InstitutionProfile.objects.select_related("user", "institution_type").all()
    return render(
        request, "accounts/shop_list.html",
        {"shops": shops, "institutions": institutions}
    )


@login_required
@role_required(["shop_owner", "institution"])
def worker_list(request):
    """دليل الكوادر:
    - للمؤسسات التعليمية: يعرض الأكاديميين افتراضياً باسم «الأكاديميين».
    - لأصحاب المحلات: يعرض المهنيين افتراضياً باسم «المهنيين».
    - تصفية وبحث متقدم وسلس مع دعم التبديل بين التبويبات.
    """
    from jobs.services import (
        worker_academic_terms,
        worker_belongs_to_role_objects,
        worker_profession_names,
    )
    from accounts.models import Profession

    is_admin = request.user.is_superuser or request.user.is_staff
    is_institution_viewer = (request.user.role == User.Roles.INSTITUTION)
    full_access = request.user.has_full_directory_access()
    if is_admin:
        default_type = "all"
    elif is_institution_viewer:
        default_type = WorkerProfile.WorkerType.ACADEMIC
    else:
        default_type = WorkerProfile.WorkerType.PROFESSIONAL

    # نوع الكادر المختار (أكاديمي / مهني / الكل)
    worker_type_param = request.GET.get("worker_type")
    if worker_type_param is None:
        selected_type = default_type
    else:
        selected_type = worker_type_param.strip()
    if selected_type not in (
        WorkerProfile.WorkerType.PROFESSIONAL,
        WorkerProfile.WorkerType.ACADEMIC,
        "all",
    ):
        selected_type = default_type

    q_text = (request.GET.get("profession", "") or request.GET.get("q", "")).strip()
    city = request.GET.get("city", "").strip()
    role_filter = request.GET.get("role", "").strip()

    from django.db.models import Q
    from jobs.models import DirectJobSeekRequest
    now = timezone.now()
    seeking_user_ids = DirectJobSeekRequest.objects.filter(
        status__in=["pending", "contacted"],
    ).filter(
        Q(expires_at__isnull=True) | Q(expires_at__gte=now)
    ).values_list("user_id", flat=True)
    workers_qs = WorkerProfile.objects.select_related(
        "user", "profession", "profession_2", "profession_3", "spec_main", "spec_second",
    ).filter(user__role=User.Roles.WORKER, user_id__in=seeking_user_ids)

    if q_text:
        prof_qs = Profession.objects.filter(name__icontains=q_text)
        query = (
            Q(university__icontains=q_text)
            | Q(spec_main__name__icontains=q_text)
            | Q(spec_second__name__icontains=q_text)
            | Q(user__full_name__icontains=q_text)
            | Q(user__username__icontains=q_text)
        )
        if prof_qs.exists():
            query |= Q(profession__in=prof_qs) | Q(profession_2__in=prof_qs) | Q(profession_3__in=prof_qs)
        else:
            query |= Q(profession__name__icontains=q_text)
        workers_qs = workers_qs.filter(query)

    if city:
        workers_qs = workers_qs.filter(user__city__icontains=city)

    # النطاق الصارم مع فصل المسارين:
    # - تبويب المهنيين = مطابقة المهنة فقط
    # - تبويب الأكاديميين = مطابقة التخصص فقط
    # حتى لو كان الحساب أكاديمياً وله مهنة، يظهر في المهنيين بمهنته فقط.
    activity = None
    employer_scope_name = ""
    scoped_roles = []
    if is_admin:
        scoped_workers = list(workers_qs)
        for worker in scoped_workers:
            worker.prof_match = bool(worker_profession_names(worker, include_related=False))
            worker.acad_match = bool(worker_academic_terms(worker))
    else:
        try:
            shop = request.user.shop_profile
        except Exception:
            shop = None

        if shop is not None:
            scoped_roles = list(shop.get_activity_roles())
            if shop.activity_id:
                activity = shop.activity
                employer_scope_name = activity.name if activity else ""
        else:
            try:
                institution = request.user.institution_profile
            except Exception:
                institution = None
            if institution is not None:
                scoped_roles = list(institution.get_activity_roles())
                if institution.institution_type_id:
                    employer_scope_name = institution.institution_type.name

        scoped_workers = []
        for worker in workers_qs:
            flags = worker_belongs_to_role_objects(worker, scoped_roles)
            worker.prof_match = flags["professional"]
            worker.acad_match = flags["academic"]
            if worker.prof_match or worker.acad_match:
                scoped_workers.append(worker)

    counts = {
        "all": len(scoped_workers),
        "professional": sum(1 for w in scoped_workers if w.prof_match),
        "academic": sum(1 for w in scoped_workers if w.acad_match),
    }

    # تصفية حسب نوع الكادر المختار
    if role_filter:
        rf = role_filter.lower()
        filtered_workers = []
        for worker in scoped_workers:
            names = worker_profession_names(worker, include_related=False) + worker_academic_terms(worker)
            if any(rf in str(name).lower() for name in names if name):
                filtered_workers.append(worker)
        scoped_workers = filtered_workers

    if selected_type == WorkerProfile.WorkerType.PROFESSIONAL:
        display_workers = [w for w in scoped_workers if w.prof_match]
    elif selected_type == WorkerProfile.WorkerType.ACADEMIC:
        display_workers = [w for w in scoped_workers if w.acad_match]
    else:
        display_workers = scoped_workers

    for worker in display_workers:
        worker.display_track = selected_type

    if is_admin:
        page_title = "دليل الكوادر (المهنيين والأكاديميين)"
    elif selected_type == WorkerProfile.WorkerType.ACADEMIC:
        page_title = "الأكاديميين"
    elif selected_type == WorkerProfile.WorkerType.PROFESSIONAL:
        page_title = "المهنيين"
    else:
        page_title = "دليل الكوادر (المهنيين والأكاديميين)"

    unlock_stats = (
        request.user.get_directory_unlock_stats()
        if (request.user.is_employer() or is_admin)
        else None
    )
    unlocked_worker_ids = set()
    if request.user.is_employer():
        from .models import DirectoryUnlock
        unlocked_worker_ids = set(
            DirectoryUnlock.objects.filter(employer=request.user).values_list("worker_id", flat=True)
        )

    return render(
        request, "accounts/worker_list.html",
        {
            "workers": display_workers,
            "worker_type": selected_type,
            "counts": counts,
            "full_access": request.user.has_full_directory_access(),
            "unlock_stats": unlock_stats,
            "unlocked_worker_ids": unlocked_worker_ids,
            "subscription_info": request.user.get_subscription_details(),
            "employer_activity": activity,
            "employer_scope_name": employer_scope_name,
            "is_institution_viewer": is_institution_viewer,
            "q": q_text,
            "city": city,
            "role_filter": role_filter,
            "page_title": page_title,
        },
    )


@login_required
def profile_detail(request, username):
    """عرض بروفايل: يمنع رؤية نفس الفئة (عامل لا يرى عامل، صاحب عمل لا يرى صاحب عمل)."""
    profile_user = get_object_or_404(User.objects.select_related("worker_profile", "shop_profile", "institution_profile"), username=username)
    if request.user.role == profile_user.role and request.user != profile_user:
        messages.error(request, "لا يمكنك عرض حسابات من نفس فئتك، فقط الفئة المعاكسة.")
        return redirect("accounts:dashboard")

    # فحص الوصول الكامل: المشترك يرى كل شيء، غير المشترك لا تُفتح له تفاصيل الكادر
    full_access = True
    if profile_user.role == User.Roles.WORKER and request.user != profile_user and request.user.is_employer():
        full_access = request.user.has_full_directory_access()
        if not full_access:
            messages.warning(
                request,
                "بيانات الكوادر وتفاصيل التواصل متاحة لأصحاب العمل المشتركين فقط — يرجى تفعيل إحدى باقات الاشتراك.",
            )
            return redirect("jobs:subscription_plans")
        # فتح الملف يُحسب مرة واحدة فقط من رصيد الباقة/التجربة
        if not request.user.unlock_worker(profile_user):
            stats = request.user.get_directory_unlock_stats()
            extra = ""
            if not stats.get("unlimited"):
                extra = f" (المتاح حالياً: {stats.get('remaining', 0)} ملف)"
            messages.warning(
                request,
                "لقد استنفدت رصيد فتح الملفات  المتاح لك" + extra
                + " — يرجى ترقية باقتك لفتح ملفات إضافية.",
            )
            return redirect("jobs:subscription_plans")

    # جلب الوظائف الفرعية التابعة لنشاط المحل أو نوع المؤسسة مع طلبات الوظائف
    sp_roles = []
    ip_roles = []
    my_role_requests = []
    if profile_user.role == User.Roles.SHOP_OWNER:
        sp = getattr(profile_user, "shop_profile", None)
        if sp:
            sp_roles = sp.get_activity_roles()
            if request.user == profile_user:
                my_role_requests = ActivityRoleRequest.objects.filter(shop=sp).order_by("-created_at")
    elif profile_user.role == User.Roles.INSTITUTION:
        ip = getattr(profile_user, "institution_profile", None)
        if ip:
            ip_roles = ip.get_activity_roles()
            if request.user == profile_user:
                my_role_requests = ActivityRoleRequest.objects.filter(institution=ip).order_by("-created_at")

    return render(
        request,
        "accounts/profile_detail.html",
        {
            "profile_user": profile_user,
            "ratings": _Rating.objects.filter(to_user=profile_user).select_related("from_user"),
            "full_access": full_access,
            "sp_roles": sp_roles,
            "ip_roles": ip_roles,
            "my_role_requests": my_role_requests,
        },
    )


@login_required
def complete_profile(request):
    """شاشة إكمال البيانات المؤجلة بعد تسجيل الدخول — لجميع فئات المستخدمين."""
    user = request.user
    if user.is_staff or user.is_superuser:
        return redirect("admin_dashboard")
    if user.is_verified():
        messages.info(request, "حسابك موثّق ومكتمل بالفعل.")
        return redirect("accounts:dashboard")

    role = user.role
    profile = None
    worker_type = None
    require_email = not bool((user.email or "").strip())

    if role == User.Roles.WORKER:
        profile = getattr(user, "worker_profile", None)
        worker_type = getattr(profile, "worker_type", WorkerProfile.WorkerType.PROFESSIONAL)
        FormClass = (
            AcademicCompleteProfileForm
            if worker_type == WorkerProfile.WorkerType.ACADEMIC
            else ProfessionalCompleteProfileForm
        )
        require_id = not bool(profile and profile.id_image)
        if request.method == "POST":
            form = FormClass(request.POST, request.FILES, require_id_image=require_id, require_email=require_email)
            if form.is_valid():
                cd = form.cleaned_data
                user.city = cd["city"]
                if cd.get("email"):
                    user.email = cd["email"].strip()
                user.notes = cd.get("notes", "")
                user.profile_completed = True
                if user.verification_status == User.VerificationStatus.REJECTED:
                    user.verification_status = User.VerificationStatus.PENDING
                    user.verification_rejection_reason = ""
                    user.verification_issue_field = ""
                user.save(update_fields=[
                    "city", "email", "notes", "profile_completed",
                    "verification_status", "verification_rejection_reason", "verification_issue_field",
                ])
                if profile:
                    profile.district = cd.get("district", "")
                    profile.experience_years = cd.get("experience_years", 0) or 0
                    profile.bio = cd.get("bio", "")
                    profile.notes = cd.get("notes", "")
                    if cd.get("cv_file"):
                        profile.cv_file = cd["cv_file"]
                    if cd.get("id_image"):
                        profile.id_image = cd["id_image"]
                    if worker_type == WorkerProfile.WorkerType.ACADEMIC:
                        profile.university = cd.get("university", "")
                        profile.is_studying = bool(cd.get("is_studying"))
                        profile.graduation_year = None if profile.is_studying else cd.get("graduation_year")
                    else:
                        profile.daily_rate = cd.get("daily_rate")
                    profile.save()
                messages.success(request, "تم إكمال بياناتك بنجاح! حسابك الآن قيد المراجعة والتوثيق لدى فريق الدعم.")
                return redirect("accounts:dashboard")
        else:
            initial = {
                "city": user.city,
                "email": user.email,
                "notes": user.notes or (profile.notes if profile else ""),
                "district": profile.district if profile else "",
                "experience_years": profile.experience_years if profile else 0,
                "bio": profile.bio if profile else "",
            }
            if worker_type == WorkerProfile.WorkerType.ACADEMIC and profile:
                initial.update({
                    "university": profile.university,
                    "is_studying": profile.is_studying,
                    "graduation_year": profile.graduation_year,
                })
            elif profile:
                initial["daily_rate"] = profile.daily_rate
            form = FormClass(initial=initial, require_id_image=require_id, require_email=require_email)

    elif role == User.Roles.SHOP_OWNER:
        profile = getattr(user, "shop_profile", None)
        require_id = not bool(profile and profile.id_image)
        require_shop = not bool(profile and profile.shop_image)
        if request.method == "POST":
            form = ShopCompleteProfileForm(
                request.POST, request.FILES,
                require_id_image=require_id, require_shop_image=require_shop, require_email=require_email,
            )
            if form.is_valid():
                cd = form.cleaned_data
                user.city = cd["city"]
                if cd.get("email"):
                    user.email = cd["email"].strip()
                user.notes = cd.get("notes", "")
                user.profile_completed = True
                if user.verification_status == User.VerificationStatus.REJECTED:
                    user.verification_status = User.VerificationStatus.PENDING
                    user.verification_rejection_reason = ""
                    user.verification_issue_field = ""
                user.save(update_fields=[
                    "city", "email", "notes", "profile_completed",
                    "verification_status", "verification_rejection_reason", "verification_issue_field",
                ])
                if profile:
                    profile.address = cd.get("address", "")
                    if cd.get("latitude") is not None and cd.get("longitude") is not None:
                        profile.latitude = cd["latitude"]
                        profile.longitude = cd["longitude"]
                    profile.description = cd.get("description", "")
                    profile.commercial_reg_no = cd.get("commercial_reg_no", "")
                    profile.notes = cd.get("notes", "")
                    if cd.get("id_image"):
                        profile.id_image = cd["id_image"]
                    if cd.get("shop_image"):
                        profile.shop_image = cd["shop_image"]
                    profile.save()
                messages.success(request, "تم إكمال بيانات محلك بنجاح! حسابك الآن قيد المراجعة والتوثيق لدى فريق الدعم.")
                return redirect("accounts:dashboard")
        else:
            initial = {
                "city": user.city,
                "email": user.email,
                "notes": user.notes or (profile.notes if profile else ""),
                "address": profile.address if profile else "",
                "latitude": profile.latitude if profile else None,
                "longitude": profile.longitude if profile else None,
                "description": profile.description if profile else "",
                "commercial_reg_no": profile.commercial_reg_no if profile else "",
            }
            form = ShopCompleteProfileForm(
                initial=initial, require_id_image=require_id, require_shop_image=require_shop, require_email=require_email
            )

    elif role == User.Roles.INSTITUTION:
        profile = getattr(user, "institution_profile", None)
        require_id = not bool(profile and profile.id_image)
        require_inst = not bool(profile and profile.institution_image)
        if request.method == "POST":
            form = InstitutionCompleteProfileForm(
                request.POST, request.FILES,
                require_id_image=require_id, require_institution_image=require_inst, require_email=require_email,
            )
            if form.is_valid():
                cd = form.cleaned_data
                user.city = cd["city"]
                if cd.get("email"):
                    user.email = cd["email"].strip()
                user.notes = cd.get("notes", "")
                user.profile_completed = True
                if user.verification_status == User.VerificationStatus.REJECTED:
                    user.verification_status = User.VerificationStatus.PENDING
                    user.verification_rejection_reason = ""
                    user.verification_issue_field = ""
                user.save(update_fields=[
                    "city", "email", "notes", "profile_completed",
                    "verification_status", "verification_rejection_reason", "verification_issue_field",
                ])
                if profile:
                    profile.address = cd.get("address", "")
                    if cd.get("latitude") is not None and cd.get("longitude") is not None:
                        profile.latitude = cd["latitude"]
                        profile.longitude = cd["longitude"]
                    profile.description = cd.get("description", "")
                    profile.commercial_reg_no = cd.get("commercial_reg_no", "")
                    profile.notes = cd.get("notes", "")
                    if cd.get("id_image"):
                        profile.id_image = cd["id_image"]
                    if cd.get("institution_image"):
                        profile.institution_image = cd["institution_image"]
                    profile.save()
                messages.success(request, "تم إكمال بيانات المؤسسة بنجاح! حسابك الآن قيد المراجعة والتوثيق لدى فريق الدعم.")
                return redirect("accounts:dashboard")
        else:
            initial = {
                "city": user.city,
                "email": user.email,
                "notes": user.notes or (profile.notes if profile else ""),
                "address": profile.address if profile else "",
                "latitude": profile.latitude if profile else None,
                "longitude": profile.longitude if profile else None,
                "description": profile.description if profile else "",
                "commercial_reg_no": profile.commercial_reg_no if profile else "",
            }
            form = InstitutionCompleteProfileForm(
                initial=initial, require_id_image=require_id, require_institution_image=require_inst, require_email=require_email
            )
    else:
        return redirect("accounts:dashboard")

    return render(
        request,
        "accounts/complete_profile.html",
        {
            "form": form,
            "role": role,
            "worker_type": worker_type,
            "profile": profile,
        },
    )


@login_required
def fix_verification(request):
    """شاشة مراجعة وتصحيح البيانات في حال وجود ملاحظات من فريق الدعم."""
    user = request.user
    role = user.role

    # الحساب الموثق مغلق التعديل — لا وصول مباشر بالرابط بعد الاعتماد
    if user.is_verified() and not user.is_superuser:
        messages.info(request, "حسابك موثق ومعتمد — البيانات الشخصية مغلقة ولا يمكن تعديلها.")
        return redirect("accounts:dashboard")

    if role == User.Roles.WORKER:
        profile = getattr(user, "worker_profile", None)
        if request.method == "POST":
            form = WorkerCorrectionForm(request.POST, request.FILES)
            if form.is_valid():
                cd = form.cleaned_data
                user.full_name = cd["full_name"]
                user.city = cd["city"]
                user.verification_status = User.VerificationStatus.PENDING
                user.verification_rejection_reason = ""
                user.verification_issue_field = ""
                user.save(update_fields=["full_name", "city", "verification_status", "verification_rejection_reason", "verification_issue_field"])

                if profile:
                    profile.district = cd.get("district", "")
                    profile.national_id = cd.get("national_id", "")
                    profile.bio = cd.get("bio", "")
                    profile.notes = cd.get("notes", "")
                    if cd.get("gender"):
                        profile.gender = cd["gender"]
                    if cd.get("id_image"):
                        profile.id_image = cd["id_image"]
                    profile.save()
                messages.success(request, "تم حفظ التعديلات بنجاح وإرسال حسابك للمراجعة والاعتماد لدى فريق الدعم.")
                return redirect("accounts:dashboard")
        else:
            initial = {
                "full_name": user.full_name,
                "city": user.city,
                "district": profile.district if profile else "",
                "national_id": profile.national_id if profile else "",
                "bio": profile.bio if profile else "",
            }
            form = WorkerCorrectionForm(initial=initial)

    elif role == User.Roles.SHOP_OWNER:
        profile = getattr(user, "shop_profile", None)
        if request.method == "POST":
            form = ShopCorrectionForm(request.POST, request.FILES)
            if form.is_valid():
                cd = form.cleaned_data
                user.full_name = cd["full_name"]
                user.city = cd["city"]
                user.verification_status = User.VerificationStatus.PENDING
                user.verification_rejection_reason = ""
                user.verification_issue_field = ""
                user.save(update_fields=["full_name", "city", "verification_status", "verification_rejection_reason", "verification_issue_field"])

                if profile:
                    profile.shop_name = cd["shop_name"]
                    profile.address = cd.get("address", "")
                    if cd.get("latitude") is not None and cd.get("longitude") is not None:
                        profile.latitude = cd["latitude"]
                        profile.longitude = cd["longitude"]
                    profile.commercial_reg_no = cd.get("commercial_reg_no", "")
                    if cd.get("id_image"):
                        profile.id_image = cd["id_image"]
                    if cd.get("shop_image"):
                        profile.shop_image = cd["shop_image"]
                    profile.save()
                messages.success(request, "تم حفظ التعديلات بنجاح وإرسال حسابك للمراجعة والاعتماد لدى فريق الدعم.")
                return redirect("accounts:dashboard")
        else:
            initial = {
                "shop_name": profile.shop_name if profile else "",
                "full_name": user.full_name,
                "city": user.city,
                "address": profile.address if profile else "",
                "latitude": profile.latitude if profile else None,
                "longitude": profile.longitude if profile else None,
                "commercial_reg_no": profile.commercial_reg_no if profile else "",
            }
            form = ShopCorrectionForm(initial=initial)

    elif role == User.Roles.INSTITUTION:
        profile = getattr(user, "institution_profile", None)
        if request.method == "POST":
            form = InstitutionCorrectionForm(request.POST, request.FILES)
            if form.is_valid():
                cd = form.cleaned_data
                user.full_name = cd["manager_name"]
                user.city = cd["city"]
                user.verification_status = User.VerificationStatus.PENDING
                user.verification_rejection_reason = ""
                user.verification_issue_field = ""
                user.save(update_fields=["full_name", "city", "verification_status", "verification_rejection_reason", "verification_issue_field"])

                if profile:
                    profile.institution_name = cd["institution_name"]
                    profile.manager_name = cd["manager_name"]
                    profile.address = cd.get("address", "")
                    if cd.get("latitude") is not None and cd.get("longitude") is not None:
                        profile.latitude = cd["latitude"]
                        profile.longitude = cd["longitude"]
                    profile.commercial_reg_no = cd.get("commercial_reg_no", "")
                    if cd.get("id_image"):
                        profile.id_image = cd["id_image"]
                    if cd.get("institution_image"):
                        profile.institution_image = cd["institution_image"]
                    profile.save()
                messages.success(request, "تم حفظ التعديلات بنجاح وإرسال حسابك للمراجعة والاعتماد لدى فريق الدعم.")
                return redirect("accounts:dashboard")
        else:
            initial = {
                "institution_name": profile.institution_name if profile else "",
                "manager_name": profile.manager_name if profile else user.full_name,
                "city": user.city,
                "address": profile.address if profile else "",
                "latitude": profile.latitude if profile else None,
                "longitude": profile.longitude if profile else None,
                "commercial_reg_no": profile.commercial_reg_no if profile else "",
            }
            form = InstitutionCorrectionForm(initial=initial)
    else:
        messages.info(request, "حسابك لا يحتاج لتصحيح بيانات.")
        return redirect("accounts:dashboard")

    return render(
        request,
        "accounts/fix_verification.html",
        {
            "form": form,
            "user_obj": user,
            "profile": profile,
            "issue_field": user.verification_issue_field,
            "rejection_reason": user.verification_rejection_reason,
        },
    )


@login_required
def subscription_counters(request):
    """واجهة JSON لعدادات الباقة الحية — تُستخدم للتحديث اللحظي بدون إعادة تحميل."""
    from django.http import JsonResponse

    request.user.refresh_subscription_status()
    info = request.user.get_subscription_details()
    expires_at = info.get("expires_at")
    return JsonResponse({
        "ok": True,
        "state": info.get("state"),
        "account_type": info.get("account_type"),
        "plan_name": info.get("plan_name"),
        "remaining_days": info.get("remaining_days"),
        "expires_at_display": timezone.localtime(expires_at).strftime("%Y/%m/%d") if expires_at else "",
        "is_active": info.get("is_active"),
        "counters": request.user.get_live_counters(info=info),
    })


@staff_member_required
def admin_dashboard(request):
    import uuid
    from .models import Profession, Specialization, InstitutionType, ShopActivity, ActivityRole, User, WorkerProfile, ShopProfile, InstitutionProfile, PaymentWallet
    from jobs.models import Job, Application, DirectJobSeekRequest

    if request.method == "POST":
        action = request.POST.get("action")
        if action == "add_wallet":
            w_name = (request.POST.get("name") or "").strip()
            w_icon = (request.POST.get("icon") or "💳").strip()
            w_number = (request.POST.get("account_number") or "").strip()
            w_account_name = (request.POST.get("account_name") or "").strip()
            w_note = (request.POST.get("payment_note") or "").strip()

            if not w_name:
                messages.error(request, "يرجى كتابة اسم المحفظة.")
            elif not w_number:
                messages.error(request, "يرجى إدخال رقم الحساب / المحفظة.")
            elif PaymentWallet.objects.filter(name__iexact=w_name, account_number=w_number).exists():
                messages.error(request, f"المحفظة «{w_name}» بنفس الرقم موجودة مسبقاً!")
            else:
                PaymentWallet.objects.create(
                    name=w_name,
                    icon=w_icon,
                    account_number=w_number,
                    account_name=w_account_name,
                    payment_note=w_note,
                    is_active=True,
                )
                cache.delete("admin_dashboard_metrics")
                messages.success(request, f"تمت إضافة محفظة الدفع «{w_name}» بنجاح!")
            return redirect("admin_dashboard")

        elif action == "delete_wallet":
            wallet_id = request.POST.get("wallet_id")
            try:
                wallet = PaymentWallet.objects.get(pk=wallet_id)
                wallet_name = wallet.name
                wallet.delete()
                cache.delete("admin_dashboard_metrics")
                messages.success(request, f"تم حذف محفظة «{wallet_name}» بنجاح.")
            except PaymentWallet.DoesNotExist:
                messages.error(request, "المحفظة غير موجودة.")
            return redirect("admin_dashboard")

        elif action == "toggle_wallet":
            wallet_id = request.POST.get("wallet_id")
            try:
                wallet = PaymentWallet.objects.get(pk=wallet_id)
                wallet.is_active = not wallet.is_active
                wallet.save(update_fields=["is_active"])
                status_text = "تفعيل" if wallet.is_active else "تعطيل"
                messages.success(request, f"تم {status_text} محفظة «{wallet.name}».")
            except PaymentWallet.DoesNotExist:
                messages.error(request, "المحفظة غير موجودة.")
            return redirect("admin_dashboard")

        elif action == "add_profession":
            name = (request.POST.get("name") or "").strip()
            icon = (request.POST.get("icon") or "").strip()

            if not name:
                messages.error(request, "يرجى كتابة اسم المهنة.")
            elif Profession.objects.filter(name__iexact=name).exists():
                messages.error(request, f"المهنة «{name}» موجودة بالفعل مسبقاً!")
            else:
                code = f"prof_{uuid.uuid4().hex[:12]}"
                prof = Profession.objects.create(
                    name=name,
                    icon=icon,
                    code=code,
                    is_active=True,
                )
                cache.delete("admin_dashboard_metrics")
                cache.delete("admin_profession_count_lookups")
                messages.success(request, f"تمت إضافة المهنة «{prof.name}» بنجاح!")
            return redirect("admin_dashboard")

        elif action == "add_specialization":
            name = (request.POST.get("name") or "").strip()
            icon = (request.POST.get("icon") or "").strip()
            description = (request.POST.get("description") or "").strip()

            if not name:
                messages.error(request, "يرجى كتابة اسم التخصص الأكاديمي.")
            elif Specialization.objects.filter(name__iexact=name).exists():
                messages.error(request, f"التخصص «{name}» موجود مسبقاً!")
            else:
                code = f"spec_{uuid.uuid4().hex[:12]}"
                spec = Specialization.objects.create(
                    name=name,
                    icon=icon,
                    code=code,
                    description=description,
                    is_active=True,
                )
                cache.delete("admin_dashboard_metrics")
                messages.success(request, f"تمت إضافة التخصص الأكاديمي «{spec.name}» بنجاح!")
            return redirect("admin_dashboard")

    cache_key = "admin_dashboard_metrics"
    context = cache.get(cache_key)
    if context is None:
        from django.db.models import Q

        user_aggs = User.objects.aggregate(
            total_users=Count("id"),
            total_workers=Count("id", filter=Q(role=User.Roles.WORKER)),
            total_shops=Count("id", filter=Q(role=User.Roles.SHOP_OWNER)),
            total_institutions=Count("id", filter=Q(role=User.Roles.INSTITUTION)),
            pending_verifications=Count("id", filter=Q(verification_status=User.VerificationStatus.PENDING)),
        )
        worker_aggs = WorkerProfile.objects.aggregate(
            total_professional=Count("id", filter=Q(worker_type=WorkerProfile.WorkerType.PROFESSIONAL)),
            total_academic=Count("id", filter=Q(worker_type=WorkerProfile.WorkerType.ACADEMIC)),
        )
        job_aggs = Job.objects.aggregate(
            total_jobs=Count("id"),
            total_open_jobs=Count("id", filter=Q(status=Job.Status.OPEN)),
        )

        total_applications = Application.objects.count()
        total_seek = DirectJobSeekRequest.objects.count()

        professions = list(
            Profession.objects
            .annotate(c=Count("primary_workers"))
            .order_by("-c", "name")
        )
        any_job_professions_count = sum(1 for p in professions if p.is_any_job)
        all_active_professions = sorted([p for p in professions if p.is_active], key=lambda x: x.name)

        specializations = list(Specialization.objects.annotate(c=Count("primary_academics")).order_by("-c", "name"))
        institution_types = list(InstitutionType.objects.annotate(c=Count("institutions")).order_by("-c", "name"))
        activities = list(ShopActivity.objects.annotate(c=Count("shops")).order_by("-c", "name"))
        sub_jobs_total = ActivityRole.objects.count()

        context = {
            "total_users": user_aggs["total_users"] or 0,
            "total_workers": user_aggs["total_workers"] or 0,
            "total_professional": worker_aggs["total_professional"] or 0,
            "total_academic": worker_aggs["total_academic"] or 0,
            "total_shops": user_aggs["total_shops"] or 0,
            "total_institutions": user_aggs["total_institutions"] or 0,
            "total_jobs": job_aggs["total_jobs"] or 0,
            "total_open_jobs": job_aggs["total_open_jobs"] or 0,
            "total_applications": total_applications,
            "total_seek": total_seek,
            "pending_verifications": user_aggs["pending_verifications"] or 0,
            "any_job_professions_count": any_job_professions_count,
            "professions": professions,
            "all_active_professions": all_active_professions,
            "specializations": specializations,
            "institution_types": institution_types,
            "activities": activities,
            "sub_jobs_total": sub_jobs_total,
        }
        cache.set(cache_key, context, 60)

    # المحافظ تُجلب خارج الكاش لأنها قابلة للتغيير بشكل متكرر
    context["wallets"] = PaymentWallet.objects.all().order_by("order", "name")
    context["pending_role_requests_count"] = ActivityRoleRequest.objects.filter(
        status=ActivityRoleRequest.Status.PENDING
    ).count()

    return render(request, "admin/dashboard.html", context)


# ==============================================================================
#        شاشة إدارة الروابط: الوظائف الفرعية ↔ المهن / المهارات / التخصصات
# ==============================================================================
@staff_member_required
def admin_relations(request):
    """شاشة إدارة الربط متعدد الاتجاهات بين الوظائف الفرعية والمهن والمهارات والتخصصات.

    - تبويب لكل نوع مع فلترة وبحث.
    - لكل وظيفة فرعية: من ارتبطت به من مهن/تخصصات/مهارات، والعكس.
    - تحرير الروابط من أي اتجاه، بحيث يمكن ربط العنصر بأكثر من عنصر آخر.
    - تمييز الوظائف الفرعية غير المرتبطة بأي شيء لضمان وصولها للأشخاص المناسبين.
    """
    from collections import defaultdict
    from urllib.parse import urlencode

    from django.db.models import Q
    from django.urls import reverse

    from .models import (
        ActivityRole,
        InstitutionType,
        Profession,
        ShopActivity,
        Skill,
        Specialization,
    )

    tab = request.GET.get("type", "roles")
    if tab not in {"roles", "professions", "skills", "specializations"}:
        tab = "roles"

    def back_url(**overrides):
        params = {"type": overrides.pop("type", tab)}
        for key in ("q", "link", "activity", "itype"):
            value = overrides.pop(key, request.GET.get(key))
            if value:
                params[key] = value
        for key, value in overrides.items():
            if value:
                params[key] = value
        return f"{reverse('admin_relations')}?{urlencode(params)}"

    # -------------------- حفظ الروابط --------------------
    if request.method == "POST":
        action = request.POST.get("action", "")
        try:
            if action == "save_role_links":
                role = ActivityRole.objects.get(pk=request.POST.get("role_id"))
                prof_ids = [i for i in request.POST.getlist("professions") if i.isdigit()]
                spec_ids = [i for i in request.POST.getlist("specializations") if i.isdigit()]
                skill_ids = [i for i in request.POST.getlist("skills") if i.isdigit()]
                skill_option_ids = [i for i in request.POST.getlist("skill_options") if i.isdigit()]

                role.professions.set(prof_ids)
                role.specializations.set(spec_ids)
                role.skills.set(skill_ids)
                role.skill_options.set(skill_option_ids)

                first_prof = role.professions.first()
                first_spec = role.specializations.first()
                first_skill = role.skills.first()
                ActivityRole.objects.filter(pk=role.pk).update(
                    profession_id=first_prof.pk if first_prof else None,
                    specialization_id=first_spec.pk if first_spec else None,
                    skill_id=first_skill.pk if first_skill else None,
                )
                cache.delete("admin_dashboard_metrics")
                messages.success(request, f"تم حفظ روابط الوظيفة الفرعية «{role.name}» بنجاح.")
                return redirect(back_url())

            entity_map = {
                "save_profession_links": ("profession", "professions", Profession, "المهنة"),
                "save_specialization_links": ("specialization", "specializations", Specialization, "التخصص"),
                "save_skill_links": ("skill", "skills", Skill, "المهارة"),
            }
            if action in entity_map:
                fk_name, m2m_name, model, label = entity_map[action]
                fk_attname = f"{fk_name}_id"
                obj = model.objects.get(pk=request.POST.get("entity_id"))
                role_ids = {int(i) for i in request.POST.getlist("roles") if i.isdigit()}

                current_ids = set(
                    ActivityRole.objects.filter(
                        Q(**{fk_attname: obj.pk}) | Q(**{f"{m2m_name}__pk": obj.pk})
                    ).values_list("pk", flat=True)
                )
                getattr(obj, "linked_roles").set(role_ids)

                affected = list(
                    ActivityRole.objects.filter(pk__in=current_ids | role_ids).prefetch_related(m2m_name)
                )
                for role in affected:
                    related = list(getattr(role, m2m_name).all())
                    setattr(role, fk_attname, related[0].pk if related else None)
                if affected:
                    ActivityRole.objects.bulk_update(affected, [fk_name])

                cache.delete("admin_dashboard_metrics")
                messages.success(request, f"تم حفظ روابط {label} «{obj}» بنجاح.")
                return redirect(back_url())
        except (ActivityRole.DoesNotExist, Profession.DoesNotExist, Specialization.DoesNotExist, Skill.DoesNotExist):
            messages.error(request, "العنصر المطلوب غير موجود، ربما تم حذفه.")
        except Exception as exc:  # noqa: BLE001
            messages.error(request, f"تعذر حفظ الروابط: {exc}")
        return redirect(back_url())

    # -------------------- جلب البيانات وبناء العلاقات --------------------
    roles = list(
        ActivityRole.objects.select_related(
            "activity", "institution_type", "profession", "specialization", "skill",
        )
        .prefetch_related("professions", "specializations", "skills")
        .order_by("name")
    )
    professions = list(Profession.objects.select_related("category").order_by("name"))
    specializations = list(
        Specialization.objects.select_related("college").prefetch_related("skills").order_by("name")
    )
    skills = list(
        Skill.objects.exclude(code__startswith="opt_")
        .prefetch_related("specializations", "professions", "skill_options")
        .order_by("name")
    )

    prof_roles = defaultdict(list)
    spec_roles = defaultdict(list)
    skill_roles = defaultdict(list)
    role_rows = []
    for role in roles:
        profs = role.linked_profession_objs()
        specs = role.linked_specialization_objs()
        role_skills = role.linked_skill_objs()
        row = {
            "role": role,
            "professions": profs,
            "specializations": specs,
            "skills": role_skills,
            "linked": bool(profs or specs or role_skills),
        }
        role_rows.append(row)
        for item in profs:
            prof_roles[item.pk].append(role)
        for item in specs:
            spec_roles[item.pk].append(role)
        for item in role_skills:
            skill_roles[item.pk].append(role)

    q = (request.GET.get("q") or "").strip()
    q_lower = q.lower()
    link_filter = request.GET.get("link", "all")
    activity_filter = request.GET.get("activity") or ""
    itype_filter = request.GET.get("itype") or ""

    def role_matches(row):
        role = row["role"]
        if link_filter == "linked" and not row["linked"]:
            return False
        if link_filter == "unlinked" and row["linked"]:
            return False
        if activity_filter and str(role.activity_id or "") != activity_filter:
            return False
        if itype_filter and str(role.institution_type_id or "") != itype_filter:
            return False
        if q_lower:
            haystack = " ".join([
                role.name or "",
                role.owner_name() or "",
                *(p.name for p in row["professions"]),
                *(s.name for s in row["specializations"]),
                *(s.name for s in row["skills"]),
            ]).lower()
            if q_lower not in haystack:
                return False
        return True

    filtered_role_rows = [row for row in role_rows if role_matches(row)]

    def passes_link_filter(linked):
        if link_filter == "linked":
            return bool(linked)
        if link_filter == "unlinked":
            return not linked
        return True

    def entity_matches(name, linked_roles, extra_names=()):
        if q_lower:
            haystack = " ".join([name or "", *extra_names, *(r.name for r in linked_roles)]).lower()
            if q_lower not in haystack:
                return False
        return True

    profession_rows = []
    for profession in professions:
        linked = prof_roles.get(profession.pk, [])
        if not passes_link_filter(linked):
            continue
        if not entity_matches(profession.name, linked, [profession.category.name if profession.category else ""]):
            continue
        profession_rows.append({"obj": profession, "roles": linked, "linked": bool(linked)})

    specialization_rows = []
    for specialization in specializations:
        linked = spec_roles.get(specialization.pk, [])
        if not passes_link_filter(linked):
            continue
        if not entity_matches(specialization.name, linked, [specialization.college.name if specialization.college else ""]):
            continue
        specialization_rows.append({
            "obj": specialization,
            "roles": linked,
            "skills": list(specialization.skills.all()),
            "linked": bool(linked),
        })

    skill_rows = []
    for skill in skills:
        linked = skill_roles.get(skill.pk, [])
        if not passes_link_filter(linked):
            continue
        if not entity_matches(skill.name, linked):
            continue
        skill_rows.append({
            "obj": skill,
            "roles": linked,
            "specializations": list(skill.specializations.all()),
            "professions": list(skill.professions.all()),
            "linked": bool(linked),
        })

    # -------------------- محرر الروابط --------------------
    edit_id = request.GET.get("edit") or ""
    edit_role = edit_profession = edit_specialization = edit_skill = None
    edit_role_selected = {}
    edit_entity_selected_roles = set()

    if edit_id.isdigit():
        edit_pk = int(edit_id)
        if tab == "roles":
            edit_role = ActivityRole.objects.filter(pk=edit_pk).first()
            if edit_role:
                edit_role_selected = {
                    "professions": {p.pk for p in edit_role.linked_profession_objs()},
                    "specializations": {s.pk for s in edit_role.linked_specialization_objs()},
                    "skills": {s.pk for s in edit_role.linked_skill_objs()},
                    "skill_options": {o.pk for o in edit_role.skill_options.all()},
                }
        elif tab == "professions":
            edit_profession = Profession.objects.filter(pk=edit_pk).first()
            if edit_profession:
                edit_entity_selected_roles = set(
                    ActivityRole.objects.filter(
                        Q(profession_id=edit_profession.pk) | Q(professions__pk=edit_profession.pk)
                    ).values_list("pk", flat=True)
                )
        elif tab == "specializations":
            edit_specialization = Specialization.objects.filter(pk=edit_pk).first()
            if edit_specialization:
                edit_entity_selected_roles = set(
                    ActivityRole.objects.filter(
                        Q(specialization_id=edit_specialization.pk) | Q(specializations__pk=edit_specialization.pk)
                    ).values_list("pk", flat=True)
                )
        elif tab == "skills":
            edit_skill = Skill.objects.filter(pk=edit_pk).first()
            if edit_skill:
                edit_entity_selected_roles = set(
                    ActivityRole.objects.filter(
                        Q(skill_id=edit_skill.pk) | Q(skills__pk=edit_skill.pk)
                    ).values_list("pk", flat=True)
                )

    # -------------------- مؤشرات الملخص --------------------
    linked_roles_count = sum(1 for row in role_rows if row["linked"])
    summary = {
        "roles": len(roles),
        "roles_linked": linked_roles_count,
        "roles_unlinked": len(roles) - linked_roles_count,
        "professions": len(professions),
        "professions_linked": sum(1 for p in professions if prof_roles.get(p.pk)),
        "skills": len(skills),
        "skills_linked": sum(1 for s in skills if skill_roles.get(s.pk)),
        "specializations": len(specializations),
        "specializations_linked": sum(1 for s in specializations if spec_roles.get(s.pk)),
    }

    context = {
        "tab": tab,
        "q": q,
        "link_filter": link_filter,
        "activity_filter": activity_filter,
        "itype_filter": itype_filter,
        "activities": ShopActivity.objects.filter(is_active=True).order_by("name"),
        "institution_types": InstitutionType.objects.filter(is_active=True).order_by("name"),
        "role_rows": filtered_role_rows,
        "profession_rows": profession_rows,
        "specialization_rows": specialization_rows,
        "skill_rows": skill_rows,
        "all_roles": roles,
        "all_professions": professions,
        "all_specializations": specializations,
        "all_skills": skills,
        "edit_role": edit_role,
        "edit_profession": edit_profession,
        "edit_specialization": edit_specialization,
        "edit_skill": edit_skill,
        "edit_role_selected": edit_role_selected,
        "edit_entity_selected_roles": edit_entity_selected_roles,
        "summary": summary,
    }
    return render(request, "admin/relations.html", context)


@login_required
def rate_user(request, username):
    if not request.user.profile_completed or not request.user.is_verified():
        messages.warning(request, "يجب إكمال بياناتك وتوثيق حسابك أولاً قبل التقييم.")
        return redirect("accounts:dashboard")
    from django.shortcuts import get_object_or_404, redirect
    from django.contrib import messages
    from django.contrib.auth import get_user_model
    User = get_user_model()
    target = get_object_or_404(User.objects.select_related("worker_profile", "shop_profile", "institution_profile"), username=username)
    if target == request.user:
        messages.error(request, "لا يمكنك تقييم نفسك")
        return redirect("accounts:profile_detail", username=username)
    if request.method == "POST":
        form = RatingForm(request.POST)
        if form.is_valid():
            r = form.save(commit=False)
            r.from_user = request.user
            r.to_user = target
            r.save()
            messages.success(request, "تم حفظ التقييم")
            return redirect("accounts:profile_detail", username=username)
    else:
        form = RatingForm()
    return render(request, "accounts/rate_user.html", {"form": form, "target": target})


# ==============================================================================
#                 إحصائيات انتشار المنصة (كيف تعرفت على المنصة)
# ==============================================================================
@staff_member_required
def discovery_stats_view(request):
    """
    شاشة إحصائيات انتشار المنصة:
    عرض أعداد ونسب المستخدمين المسجلين حسب كل وسيلة تعرف على المنصة مع تفاصيل ورسوم بيانية.
    """
    from django.db.models import Q
    from datetime import timedelta

    if request.method == "POST":
        action = request.POST.get("action")
        if action == "add_source":
            name = (request.POST.get("name") or "").strip()
            icon = (request.POST.get("icon") or "🌐").strip()
            order = int(request.POST.get("order") or 0)
            if not name:
                messages.error(request, "يرجى إدخال اسم الوسيلة.")
            elif PlatformDiscoverySource.objects.filter(name__iexact=name).exists():
                messages.error(request, f"الوسيلة «{name}» موجودة بالفعل.")
            else:
                PlatformDiscoverySource.objects.create(name=name, icon=icon, order=order, is_active=True)
                messages.success(request, f"تمت إضافة الوسيلة «{name}» بنجاح.")
            return redirect("accounts:admin_discovery_stats")
        elif action == "toggle_source":
            source_id = request.POST.get("source_id")
            source = get_object_or_404(PlatformDiscoverySource, pk=source_id)
            source.is_active = not source.is_active
            source.save(update_fields=["is_active"])
            status_text = "تفعيل" if source.is_active else "تعطيل"
            messages.success(request, f"تم {status_text} الوسيلة «{source.name}» بنجاح.")
            return redirect("accounts:admin_discovery_stats")
        elif action == "delete_source":
            source_id = request.POST.get("source_id")
            source = get_object_or_404(PlatformDiscoverySource, pk=source_id)
            source_name = source.name
            source.delete()
            messages.success(request, f"تم حذف الوسيلة «{source_name}» بنجاح.")
            return redirect("accounts:admin_discovery_stats")

    # Filters
    period = request.GET.get("period", "all")
    role_filter = request.GET.get("role", "all")
    now = timezone.now()

    users_qs = User.objects.all()

    if period == "today":
        start_of_day = now.replace(hour=0, minute=0, second=0, microsecond=0)
        users_qs = users_qs.filter(date_joined__gte=start_of_day)
    elif period == "week":
        users_qs = users_qs.filter(date_joined__gte=now - timedelta(days=7))
    elif period == "month":
        users_qs = users_qs.filter(date_joined__gte=now - timedelta(days=30))

    if role_filter in (User.Roles.WORKER, User.Roles.SHOP_OWNER, User.Roles.INSTITUTION):
        users_qs = users_qs.filter(role=role_filter)

    total_filtered_users = users_qs.count()

    sources = list(PlatformDiscoverySource.objects.all().order_by("order", "id"))
    sources_stats = []
    total_with_source = 0

    for s in sources:
        s_users = users_qs.filter(discovery_source=s)
        cnt = s_users.count()
        total_with_source += cnt
        workers_cnt = s_users.filter(role=User.Roles.WORKER).count()
        shops_cnt = s_users.filter(role=User.Roles.SHOP_OWNER).count()
        insts_cnt = s_users.filter(role=User.Roles.INSTITUTION).count()
        pct = round((cnt / total_filtered_users * 100), 1) if total_filtered_users > 0 else 0
        sources_stats.append({
            "source": s,
            "count": cnt,
            "percentage": pct,
            "workers_count": workers_cnt,
            "shops_count": shops_cnt,
            "institutions_count": insts_cnt,
        })

    # Users without a registered discovery source
    unspecified_count = users_qs.filter(discovery_source__isnull=True).count()
    unspecified_pct = round((unspecified_count / total_filtered_users * 100), 1) if total_filtered_users > 0 else 0

    sources_stats.sort(key=lambda x: x["count"], reverse=True)

    recent_users = users_qs.select_related(
        "discovery_source", "worker_profile", "shop_profile", "institution_profile"
    ).order_by("-date_joined")[:30]

    context = {
        "total_users": total_filtered_users,
        "total_with_source": total_with_source,
        "unspecified_count": unspecified_count,
        "unspecified_pct": unspecified_pct,
        "sources_stats": sources_stats,
        "sources": sources,
        "period": period,
        "role_filter": role_filter,
        "recent_users": recent_users,
    }
    return render(request, "admin/discovery_stats.html", context)


# ==============================================================================
#                 نظام النشر والإحالات والمكافآت (Referral Program)
# ==============================================================================
@staff_member_required
def referrals_dashboard_view(request):
    """
    شاشة إدارة نظام النشر والإحالات:
    - فرز التسجيلات حسب رقم هاتف الناشر
    - إظهار العداد لكل شخص
    - إمكانية تهيئة العداد (تصفيره) بعد منحه الجائزة / باقة الاشتراك
    - إمكانية الحذف لسجل فردي أو للناشر بالكامل
    """
    from django.db.models import Q
    from collections import defaultdict
    from datetime import timedelta

    settings = PlatformSettings.get_settings()
    target_count = settings.referral_reward_target or 5

    if request.method == "POST":
        action = request.POST.get("action")

        if action == "update_target":
            try:
                new_target = int(request.POST.get("target_count") or 5)
                if new_target > 0:
                    settings.referral_reward_target = new_target
                    settings.save(update_fields=["referral_reward_target"])
                    target_count = new_target
                    messages.success(request, f"تم تحديث العدد المطلوب للحصول على باقة الاشتراك إلى {new_target} تسجيلات.")
            except ValueError:
                messages.error(request, "يرجى إدخال رقم صحيح.")
            return redirect("accounts:admin_referrals")

        elif action == "reset_counter":
            # تهيئة العداد بعد منحه الجائزة
            referrer_phone = (request.POST.get("referrer_phone") or "").strip()
            reward_notes = (request.POST.get("reward_notes") or "").strip()
            plan_id = request.POST.get("plan_id")

            if not referrer_phone:
                messages.error(request, "رقم هاتف الناشر غير محدد.")
                return redirect("accounts:admin_referrals")

            active_records = ReferralRecord.objects.filter(
                referrer_phone=referrer_phone, is_counter_reset=False
            )
            count = active_records.count()
            now = timezone.now()

            with transaction.atomic():
                active_records.update(
                    is_counter_reset=True,
                    reward_granted=True,
                    reward_granted_at=now,
                    reward_notes=reward_notes or "تم تسليم الجائزة وتصفير العداد",
                )

                granted_sub_msg = ""
                if plan_id:
                    plan = SubscriptionPlan.objects.filter(pk=plan_id).first()
                    digits = re.sub(r"\D", "", referrer_phone)
                    referrer_user = User.objects.filter(
                        Q(username=digits) | Q(phone__endswith=digits[-9:] if len(digits) >= 9 else digits)
                    ).first()
                    if plan and referrer_user:
                        end_date = now + timedelta(days=plan.duration_days)
                        UserSubscription.objects.create(
                            user=referrer_user,
                            plan=plan,
                            start_date=now,
                            end_date=end_date,
                            status=UserSubscription.Status.ACTIVE,
                            is_paid=True,
                            notes=f"مكافأة نظام النشر (دعوة {count} مستخدمين)",
                        )
                        referrer_user.is_subscribed = True
                        referrer_user.subscription_expires_at = end_date
                        referrer_user.save(update_fields=["is_subscribed", "subscription_expires_at"])
                        granted_sub_msg = f" وتم تفعيل باقة «{plan.name}» لحسابه بنجاح!"

            messages.success(
                request,
                f"تمت تهيئة العداد بنجاح للناشر ({referrer_phone}) بعد توثيق {count} تسجيلات{granted_sub_msg}."
            )
            return redirect("accounts:admin_referrals")

        elif action == "delete_referrer":
            referrer_phone = (request.POST.get("referrer_phone") or "").strip()
            if referrer_phone:
                deleted_cnt, _ = ReferralRecord.objects.filter(referrer_phone=referrer_phone).delete()
                messages.success(request, f"تم حذف جميع سجلات الناشر ({referrer_phone}) وعددهم {deleted_cnt} سجل.")
            return redirect("accounts:admin_referrals")

        elif action == "delete_record":
            record_id = request.POST.get("record_id")
            rec = get_object_or_404(ReferralRecord, pk=record_id)
            ref_phone = rec.referrer_phone
            rec.delete()
            messages.success(request, "تم حذف سجل الإحالة بنجاح.")
            return redirect("accounts:admin_referrals")

    q = (request.GET.get("q") or "").strip()
    status_filter = request.GET.get("status", "all")

    all_records = ReferralRecord.objects.select_related(
        "referred_user",
        "referred_user__worker_profile",
        "referred_user__shop_profile",
        "referred_user__institution_profile",
    ).order_by("-created_at")

    if q:
        all_records = all_records.filter(
            Q(referrer_phone__icontains=q) |
            Q(referrer_name__icontains=q) |
            Q(referred_user__full_name__icontains=q) |
            Q(referred_user__phone__icontains=q)
        )

    grouped = defaultdict(lambda: {
        "phone": "",
        "name": "",
        "active_count": 0,
        "rewarded_count": 0,
        "total_count": 0,
        "last_registered_at": None,
        "records": [],
    })

    for rec in all_records:
        phone = rec.referrer_phone
        data = grouped[phone]
        data["phone"] = phone
        if rec.referrer_name and not data["name"]:
            data["name"] = rec.referrer_name
        data["total_count"] += 1
        if not rec.is_counter_reset:
            data["active_count"] += 1
        else:
            data["rewarded_count"] += 1
        if not data["last_registered_at"] or rec.created_at > data["last_registered_at"]:
            data["last_registered_at"] = rec.created_at
        data["records"].append(rec)

    referrers_list = []
    total_unique_referrers = len(grouped)
    total_referred_users = sum(g["total_count"] for g in grouped.values())
    qualified_count = 0
    total_rewards_given = 0

    for phone, g in grouped.items():
        digits = re.sub(r"\D", "", phone)
        user_match = None
        if digits:
            user_match = User.objects.filter(
                Q(username=digits) | Q(phone__endswith=digits[-9:] if len(digits) >= 9 else digits)
            ).first()

        target_reached = g["active_count"] >= target_count
        if target_reached:
            qualified_count += 1
        total_rewards_given += g["rewarded_count"]

        pct = min(100, int((g["active_count"] / target_count) * 100)) if target_count > 0 else 100

        item = {
            "phone": phone,
            "name": g["name"] or (user_match.display_name if user_match else "بدون اسم"),
            "active_count": g["active_count"],
            "rewarded_count": g["rewarded_count"],
            "total_count": g["total_count"],
            "last_registered_at": g["last_registered_at"],
            "target_reached": target_reached,
            "progress_pct": pct,
            "user_match": user_match,
            "records": g["records"],
        }

        if status_filter == "target_reached" and not target_reached:
            continue
        if status_filter == "active" and (g["active_count"] == 0 or target_reached):
            continue
        if status_filter == "rewarded" and g["rewarded_count"] == 0:
            continue

        referrers_list.append(item)

    referrers_list.sort(key=lambda x: (x["target_reached"], x["active_count"], x["total_count"]), reverse=True)
    available_plans = SubscriptionPlan.objects.all().order_by("price")

    context = {
        "referrers": referrers_list,
        "total_unique_referrers": total_unique_referrers,
        "total_referred_users": total_referred_users,
        "qualified_count": qualified_count,
        "total_rewards_given": total_rewards_given,
        "target_count": target_count,
        "q": q,
        "status_filter": status_filter,
        "available_plans": available_plans,
    }
    return render(request, "admin/referrals_dashboard.html", context)


# ==============================================================================
#        طلبات إضافة وظائف فرعية جديدة للأنشطة والمؤسسات
# ==============================================================================
@login_required
def request_activity_role(request):
    """إرسال طلب إضافة وظيفة فرعية جديدة للمحل أو المؤسسة التعليمية."""
    if request.method != "POST":
        return redirect("accounts:dashboard")

    user = request.user
    name = (request.POST.get("name") or "").strip()
    description = (request.POST.get("description") or "").strip()

    if not name:
        messages.error(request, "يرجى كتابة مسمى الوظيفة الفرعية.")
        return redirect("accounts:profile_detail", username=user.username)

    shop = None
    institution = None
    activity = None
    institution_type = None

    if user.role == User.Roles.SHOP_OWNER:
        shop = getattr(user, "shop_profile", None)
        if not shop or not shop.activity:
            messages.error(request, "لا يمكن تقديم طلب: لم يتم تحديد نشاط المحل.")
            return redirect("accounts:profile_detail", username=user.username)
        activity = shop.activity
    elif user.role == User.Roles.INSTITUTION:
        institution = getattr(user, "institution_profile", None)
        if not institution or not institution.institution_type:
            messages.error(request, "لا يمكن تقديم طلب: لم يتم تحديد نوع الجهة التعليمية.")
            return redirect("accounts:profile_detail", username=user.username)
        institution_type = institution.institution_type
    else:
        messages.error(request, "تقديم طلبات الوظائف الفرعية متاح لأصحاب المحلات والمؤسسات التعليمية فقط.")
        return redirect("accounts:dashboard")

    # فحص ما إذا كانت الوظيفة موجودة مسبقاً لهذا النشاط
    existing_role = False
    if activity:
        existing_role = ActivityRole.objects.filter(
            Q(activity=activity) | Q(activities=activity),
            name__iexact=name,
        ).exists()
    elif institution_type:
        existing_role = ActivityRole.objects.filter(
            Q(institution_type=institution_type) | Q(institution_types=institution_type),
            name__iexact=name,
        ).exists()

    if existing_role:
        messages.warning(request, f"الوظيفة الفرعية «{name}» موجودة بالفعل ضمن هذا النشاط.")
        return redirect("accounts:profile_detail", username=user.username)

    # فحص وجود طلب معلق مسبقاً بنفس الاسم
    pending_exists = ActivityRoleRequest.objects.filter(
        user=user,
        name__iexact=name,
        status=ActivityRoleRequest.Status.PENDING,
    ).exists()
    if pending_exists:
        messages.warning(request, f"لديك طلب سابق بالوظيفة «{name}» قيد المراجعة حالياً من قبل الإدارة.")
        return redirect("accounts:profile_detail", username=user.username)

    ActivityRoleRequest.objects.create(
        user=user,
        shop=shop,
        institution=institution,
        activity=activity,
        institution_type=institution_type,
        name=name,
        description=description,
    )
    messages.success(request, f"تم إرسال طلب إضافة الوظيفة «{name}» بنجاح! الى الإدارة.")
    return redirect("accounts:profile_detail", username=user.username)


@staff_member_required
def admin_role_requests(request):
    """شاشة إدارة ومراجعة طلبات الوظائف الفرعية للأنشطة والمؤسسات."""
    if request.method == "POST":
        action = request.POST.get("action")
        req_id = request.POST.get("request_id")
        try:
            req_obj = ActivityRoleRequest.objects.select_related(
                "shop", "institution", "activity", "institution_type", "user"
            ).get(pk=req_id)

            if action == "approve":
                role_name = (request.POST.get("name") or req_obj.name).strip()
                role_desc = (request.POST.get("description") or req_obj.description).strip()
                admin_notes = (request.POST.get("admin_notes") or "").strip()

                role = None
                if req_obj.activity:
                    role = ActivityRole.objects.filter(
                        Q(activity=req_obj.activity) | Q(activities=req_obj.activity),
                        name__iexact=role_name,
                    ).first()
                    if not role:
                        role = ActivityRole.objects.create(
                            name=role_name,
                            description=role_desc,
                            activity=req_obj.activity,
                            is_active=True,
                        )
                    role.activities.add(req_obj.activity)
                    if req_obj.shop:
                        role.shops.add(req_obj.shop)
                elif req_obj.institution_type:
                    role = ActivityRole.objects.filter(
                        Q(institution_type=req_obj.institution_type) | Q(institution_types=req_obj.institution_type),
                        name__iexact=role_name,
                    ).first()
                    if not role:
                        role = ActivityRole.objects.create(
                            name=role_name,
                            description=role_desc,
                            institution_type=req_obj.institution_type,
                            is_active=True,
                        )
                    role.institution_types.add(req_obj.institution_type)
                    if req_obj.institution:
                        role.institutions.add(req_obj.institution)

                req_obj.name = role_name
                req_obj.description = role_desc
                req_obj.status = ActivityRoleRequest.Status.APPROVED
                req_obj.admin_notes = admin_notes
                req_obj.created_role = role
                req_obj.save()

                messages.success(request, f"تم اعتماد الطلب وتفعيل الوظيفة الفرعية «{role_name}» بنجاح!")

            elif action == "reject":
                admin_notes = (request.POST.get("admin_notes") or "").strip()
                req_obj.status = ActivityRoleRequest.Status.REJECTED
                req_obj.admin_notes = admin_notes
                req_obj.save()
                messages.warning(request, f"تم رفض طلب الوظيفة الفرعية «{req_obj.name}».")

            elif action == "delete":
                name = req_obj.name
                req_obj.delete()
                messages.info(request, f"تم حذف الطلب «{name}».")

        except ActivityRoleRequest.DoesNotExist:
            messages.error(request, "الطلب المحدد غير موجود.")
        except Exception as exc:  # noqa: BLE001
            messages.error(request, f"حدث خطأ أثناء معالجة الطلب: {exc}")

        return redirect("admin_role_requests")

    status_filter = (request.GET.get("status") or "").strip()
    target_type = (request.GET.get("type") or "").strip()
    q = (request.GET.get("q") or "").strip()

    qs = ActivityRoleRequest.objects.select_related(
        "user", "shop", "institution", "activity", "institution_type", "created_role"
    ).order_by("-created_at")

    if status_filter:
        qs = qs.filter(status=status_filter)
    if target_type == "shop":
        qs = qs.filter(shop__isnull=False)
    elif target_type == "institution":
        qs = qs.filter(institution__isnull=False)
    if q:
        qs = qs.filter(
            Q(name__icontains=q)
            | Q(description__icontains=q)
            | Q(user__username__icontains=q)
            | Q(user__first_name__icontains=q)
            | Q(user__last_name__icontains=q)
            | Q(shop__shop_name__icontains=q)
            | Q(institution__institution_name__icontains=q)
            | Q(activity__name__icontains=q)
            | Q(institution_type__name__icontains=q)
        )

    all_count = ActivityRoleRequest.objects.count()
    pending_count = ActivityRoleRequest.objects.filter(status=ActivityRoleRequest.Status.PENDING).count()
    approved_count = ActivityRoleRequest.objects.filter(status=ActivityRoleRequest.Status.APPROVED).count()
    rejected_count = ActivityRoleRequest.objects.filter(status=ActivityRoleRequest.Status.REJECTED).count()

    context = {
        "requests": qs,
        "status_filter": status_filter,
        "target_type": target_type,
        "q": q,
        "all_count": all_count,
        "pending_count": pending_count,
        "approved_count": approved_count,
        "rejected_count": rejected_count,
    }
    return render(request, "admin/role_requests.html", context)


@staff_member_required
def admin_subscriptions_view(request):
    """شاشة موحدة لإدارة اشتراكات المستخدمين ومنح الباقات حسب الفئة."""
    from datetime import timedelta
    from django.core.paginator import Paginator
    from django.db.models import Q

    if request.method == "POST":
        action = request.POST.get("action")
        user_id = request.POST.get("user_id")
        next_url = request.POST.get("next") or reverse("admin_subscriptions")
        if not next_url.startswith("/"):
            next_url = reverse("admin_subscriptions")

        target_user = User.objects.filter(
            pk=user_id, is_staff=False, is_superuser=False
        ).select_related("worker_profile").first()

        if not target_user:
            messages.error(request, "المستخدم غير موجود.")
            return redirect(next_url)

        if action == "grant_plan":
            plan_id = request.POST.get("plan_id")
            if not plan_id:
                messages.error(request, f"يرجى اختيار باقة للمستخدم ({target_user.display_name}) قبل الحفظ.")
                return redirect(next_url)

            plan = SubscriptionPlan.objects.filter(pk=plan_id).first()
            if not plan:
                messages.error(request, "الباقة المختارة غير موجودة.")
                return redirect(next_url)

            if not plan.matches_user(target_user):
                messages.error(
                    request,
                    f"الباقة «{plan.name}» غير مخصصة لفئة المستخدم ({target_user.display_name}).",
                )
                return redirect(next_url)

            now = timezone.now()
            end_date = now + timedelta(days=max(1, plan.duration_days))
            with transaction.atomic():
                UserSubscription.objects.filter(
                    user=target_user,
                    status=UserSubscription.Status.ACTIVE,
                ).update(status=UserSubscription.Status.CANCELLED)

                UserSubscription.objects.create(
                    user=target_user,
                    plan=plan,
                    start_date=now,
                    end_date=end_date,
                    status=UserSubscription.Status.ACTIVE,
                    is_paid=True,
                    notes="تم منح الباقة من شاشة إدارة اشتراكات المستخدمين",
                )
                target_user.free_jobs_quota = 0
                target_user.free_seek_quota = 0
                target_user.free_posts_quota = 0
                target_user.free_unlocks_quota = 0
                target_user.free_trial_expires_at = None
                target_user.save(update_fields=[
                    "free_jobs_quota",
                    "free_seek_quota",
                    "free_posts_quota",
                    "free_unlocks_quota",
                    "free_trial_expires_at",
                ])

            messages.success(
                request,
                f"تم منح باقة «{plan.name}» للمستخدم ({target_user.display_name}) بنجاح لمدة {plan.duration_days} يوم.",
            )
            return redirect(next_url)

        elif action == "cancel_sub":
            with transaction.atomic():
                active_subs = list(
                    UserSubscription.objects.filter(
                        user=target_user,
                        status=UserSubscription.Status.ACTIVE,
                    )
                )
                for sub in active_subs:
                    sub.status = UserSubscription.Status.CANCELLED
                    sub.save()
                if not active_subs:
                    target_user.is_subscribed = False
                    target_user.subscription_expires_at = None
                    target_user.save(update_fields=["is_subscribed", "subscription_expires_at"])

            messages.success(request, f"تم إلغاء الاشتراك النشط للمستخدم ({target_user.display_name}).")
            return redirect(next_url)

    # ---------- الفلاتر والعدادات ----------
    category = (request.GET.get("category") or "all").strip()
    status_filter = (request.GET.get("status") or "all").strip()
    q = (request.GET.get("q") or "").strip()

    base_users = User.objects.filter(is_staff=False, is_superuser=False)
    now = timezone.now()

    counts = {
        "all": base_users.count(),
        "professional": base_users.filter(role=User.Roles.WORKER).exclude(
            worker_profile__worker_type=WorkerProfile.WorkerType.ACADEMIC
        ).count(),
        "academic": base_users.filter(
            role=User.Roles.WORKER,
            worker_profile__worker_type=WorkerProfile.WorkerType.ACADEMIC,
        ).count(),
        "shop_owner": base_users.filter(role=User.Roles.SHOP_OWNER).count(),
        "institution": base_users.filter(role=User.Roles.INSTITUTION).count(),
    }

    users_qs = base_users.select_related(
        "worker_profile", "shop_profile", "institution_profile"
    ).order_by("-date_joined")

    if category == "professional":
        users_qs = users_qs.filter(role=User.Roles.WORKER).exclude(
            worker_profile__worker_type=WorkerProfile.WorkerType.ACADEMIC
        )
    elif category == "academic":
        users_qs = users_qs.filter(
            role=User.Roles.WORKER,
            worker_profile__worker_type=WorkerProfile.WorkerType.ACADEMIC,
        )
    elif category == "shop_owner":
        users_qs = users_qs.filter(role=User.Roles.SHOP_OWNER)
    elif category == "institution":
        users_qs = users_qs.filter(role=User.Roles.INSTITUTION)
    else:
        category = "all"

    if status_filter == "subscribed":
        users_qs = users_qs.filter(
            subscriptions__status=UserSubscription.Status.ACTIVE,
            subscriptions__end_date__gte=now,
        ).distinct()
    elif status_filter == "unsubscribed":
        users_qs = users_qs.exclude(
            subscriptions__status=UserSubscription.Status.ACTIVE,
            subscriptions__end_date__gte=now,
        )

    if q:
        users_qs = users_qs.filter(
            Q(full_name__icontains=q)
            | Q(username__icontains=q)
            | Q(phone__icontains=q)
            | Q(city__icontains=q)
            | Q(shop_profile__shop_name__icontains=q)
            | Q(institution_profile__institution_name__icontains=q)
        )

    filtered_count = users_qs.count()
    paginator = Paginator(users_qs, 30)
    page_obj = paginator.get_page(request.GET.get("page"))

    # الباقات المناسبة لكل فئة
    all_plans = list(
        SubscriptionPlan.objects.filter(is_active=True).order_by("order", "price", "duration_days")
    )
    plans_by_cat = {
        "professional": [
            p for p in all_plans if p.target_role in (
                SubscriptionPlan.TargetRole.ALL,
                SubscriptionPlan.TargetRole.WORKER,
                SubscriptionPlan.TargetRole.PROFESSIONAL,
            )
        ],
        "academic": [
            p for p in all_plans if p.target_role in (
                SubscriptionPlan.TargetRole.ALL,
                SubscriptionPlan.TargetRole.WORKER,
                SubscriptionPlan.TargetRole.ACADEMIC,
            )
        ],
        "shop_owner": [
            p for p in all_plans if p.target_role in (
                SubscriptionPlan.TargetRole.ALL,
                SubscriptionPlan.TargetRole.EMPLOYER,
                SubscriptionPlan.TargetRole.SHOP_OWNER,
            )
        ],
        "institution": [
            p for p in all_plans if p.target_role in (
                SubscriptionPlan.TargetRole.ALL,
                SubscriptionPlan.TargetRole.EMPLOYER,
                SubscriptionPlan.TargetRole.INSTITUTION,
            )
        ],
    }

    # جلب الاشتراك النشط الحالي لمستخدمي الصفحة الحالية دفعة واحدة
    page_user_ids = [u.id for u in page_obj.object_list]
    active_subs_map = {}
    for sub in (
        UserSubscription.objects.filter(
            user_id__in=page_user_ids,
            status=UserSubscription.Status.ACTIVE,
            end_date__gte=now,
        )
        .select_related("plan")
        .order_by("user_id", "-end_date")
    ):
        if sub.user_id not in active_subs_map:
            active_subs_map[sub.user_id] = sub

    rows = []
    for u in page_obj.object_list:
        if u.role == User.Roles.WORKER:
            wp = getattr(u, "worker_profile", None)
            if wp and wp.worker_type == WorkerProfile.WorkerType.ACADEMIC:
                cat_key = "academic"
                cat_label = "أكاديمي"
                cat_badge = "cat-academic"
            else:
                cat_key = "professional"
                cat_label = "مهني / حرفي"
                cat_badge = "cat-professional"
        elif u.role == User.Roles.SHOP_OWNER:
            cat_key = "shop_owner"
            cat_label = "صاحب محل"
            cat_badge = "cat-shop"
        else:
            cat_key = "institution"
            cat_label = "مؤسسة تعليمية"
            cat_badge = "cat-institution"

        active_sub = active_subs_map.get(u.id)
        rows.append({
            "user": u,
            "cat_key": cat_key,
            "cat_label": cat_label,
            "cat_badge": cat_badge,
            "active_sub": active_sub,
            "plans": plans_by_cat[cat_key],
        })

    context = {
        "rows": rows,
        "page_obj": page_obj,
        "category": category,
        "status_filter": status_filter,
        "q": q,
        "counts": counts,
        "filtered_count": filtered_count,
    }
    return render(request, "admin/subscriptions.html", context)



