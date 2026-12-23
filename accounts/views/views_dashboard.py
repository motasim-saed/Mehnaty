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
from django.db.models import Count, F, Q
from django.shortcuts import get_object_or_404, redirect, render
from django.http import JsonResponse
from django.urls import reverse
from django.utils import timezone
from django.views.decorators.cache import never_cache
from django.views.decorators.csrf import ensure_csrf_cookie

from jobs.models import Application, Job
from trust.models import Review
from trust.services import find_relationship

from ..auth_flow import (
    clear_pending_flow_cookie,
    clear_pending_session,
    find_user_by_phone,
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
            if (
                not profile.onboarding_skills_prompt_dismissed
                and profile.is_academic()
                and not profile.profession_id
                and not profile.skills.exists()
            ):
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
                relevant_skills = (
                    Skill.objects.filter(rel_q, is_active=True)
                    .exclude(code__startswith="opt_")
                    .distinct()
                )
                selected_skills_ids = set(profile.skills.values_list("pk", flat=True))
                if profile.skills_last_saved_at:
                    # تظهر البطاقة فقط بمجرد إضافة مهارة جديدة لتخصص أو مهنة بعد آخر حفظ
                    has_new_skills = relevant_skills.filter(
                        Q(created_at__gt=profile.skills_last_saved_at) |
                        Q(updated_at__gt=profile.skills_last_saved_at)
                    ).exclude(pk__in=selected_skills_ids).exists()
                elif not profile.onboarding_skills_prompt_dismissed:
                    # مستخدم لم يسبق له حفظ مهاراته مطلقاً ولم يفتح شاشة المهارات بعد
                    if not selected_skills_ids:
                        has_new_skills = relevant_skills.exists()
                    else:
                        has_new_skills = False
                else:
                    has_new_skills = False
        annotated_activities = get_activities_for_worker(request.user)
        matched_activities = [a for a in annotated_activities if a["is_matched"]][:6]
        annotated_jobs = get_jobs_for_worker(request.user)
        matched_jobs = [r for r in annotated_jobs if r["is_match"]][:5]
        matched_job_ids = [r["job"].pk for r in annotated_jobs]
        vacant_jobs_total = (
            Job.objects.filter(pk__in=matched_job_ids, status=Job.Status.OPEN)
            .filter(Q(expires_at__isnull=True) | Q(expires_at__gte=timezone.now()))
            .annotate(apps_count=Count("applications"))
            .filter(Q(max_applicants__isnull=True) | Q(apps_count__lt=F("max_applicants")))
            .count()
        )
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
                "vacant_jobs_total": vacant_jobs_total,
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
    ).prefetch_related(
        "skills",
        "profession__activity_roles",
        "spec_main__activity_roles",
        "skills__activity_roles",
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
        workers_qs = workers_qs.filter(user__city=city)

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
        page_title = "  (المهنيين والأكاديميين)"
    elif selected_type == WorkerProfile.WorkerType.ACADEMIC:
        page_title = "الأكاديميين"
    elif selected_type == WorkerProfile.WorkerType.PROFESSIONAL:
        page_title = "المهنيين"
    else:
        page_title = "  (المهنيين والأكاديميين)"

    unlock_stats = (
        request.user.get_directory_unlock_stats()
        if (request.user.is_employer() or is_admin)
        else None
    )
    unlocked_worker_ids = set()
    if request.user.is_employer():
        from ..models import DirectoryUnlock
        unlocked_worker_ids = set(
            DirectoryUnlock.objects.filter(employer=request.user).values_list("worker_id", flat=True)
        )

    from ..models import City
    cities = City.objects.filter(is_active=True)

    from django.core.paginator import Paginator
    page_obj = Paginator(display_workers, 20).get_page(request.GET.get("page"))

    return render(
        request, "accounts/worker_list.html",
        {
            "workers": page_obj,
            "page_obj": page_obj,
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
            "cities": cities,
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

    if request.user != profile_user and request.user.requires_complete_profile_for_action("profile_open", profile_user):
        messages.warning(
            request,
            "لقد وصلت إلى الحد المسموح لفتح الملفات — يرجى إكمال بياناتك للمتابعة.",
        )
        return redirect("accounts:complete_profile")

    # فحص الوصول الكامل: الخصم يتم فقط عند الضغط على "اعرض بيانات التواصل" بـ POST مع حماية التكرار في الجلسة
    full_access = True
    has_directory_access = True
    if profile_user.role == User.Roles.WORKER and request.user != profile_user and request.user.is_employer():
        from accounts.permissions import can_view_worker_details

        has_directory_access = can_view_worker_details(request.user, check_verification=False)
        unlocked_ids = list(request.session.get("unlocked_worker_ids", []))
        already_unlocked = can_view_worker_details(
            request.user,
            profile_user,
            session=request.session,
            check_verification=False,
            require_directory_access=False,
            check_unlock=True,
        )
        if request.method == "POST":
            if not has_directory_access:
                messages.warning(
                    request,
                    "البيانات   والتفاصيل  متاح للمشتركين فقط — يرجى الاشتراك إحدى الباقات .",
                )
                return redirect("jobs:subscription_plans")
            if not already_unlocked:
                if not request.user.unlock_worker(profile_user):
                    stats = request.user.get_directory_unlock_stats()
                    extra = ""
                    if not stats.get("unlimited"):
                        extra = f" (المتاح حالياً: {stats.get('remaining', 0)} ملف)"
                    messages.warning(
                        request,
                        "لقد استنفدت رصيد فتح الملفات " + extra
                        + "   يرجى ترقية باقتك لفتح ملفات .",
                    )
                    return redirect("jobs:subscription_plans")
                unlocked_ids.append(profile_user.pk)
                request.session["unlocked_worker_ids"] = unlocked_ids
            request.user.record_opened_profile(profile_user)
            return redirect("accounts:profile_detail", username=profile_user.username)
        full_access = already_unlocked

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

    if request.user != profile_user:
        request.user.record_opened_profile(profile_user)

    can_rate = (
        request.user.is_authenticated
        and request.user != profile_user
        and request.user.is_verified()
        and find_relationship(request.user, profile_user) is not None
    )
    my_review = (
        Review.objects.filter(from_user=request.user, to_user=profile_user).first()
        if request.user.is_authenticated
        else None
    )

    return render(
        request,
        "accounts/profile_detail.html",
        {
            "profile_user": profile_user,
            "ratings": Review.objects.filter(to_user=profile_user).select_related("from_user"),
            "can_rate": can_rate,
            "my_review": my_review,
            "full_access": full_access,
            "has_directory_access": has_directory_access,
            "sp_roles": sp_roles,
            "ip_roles": ip_roles,
            "my_role_requests": my_role_requests,
        },
    )


@login_required
def complete_profile(request):
    """شاشة إكمال البيانات الاختيارية من الملف الشخصي — لجميع فئات المستخدمين."""
    user = request.user
    if user.is_staff or user.is_superuser:
        return redirect("admin_dashboard")
    if user.profile_completed:
        messages.info(request, "بيانات حسابك مكتملة .")
        return redirect("accounts:profile_detail", username=user.username)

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
                user.verification_status = User.VerificationStatus.PENDING
                user.verification_rejection_reason = ""
                user.verification_issue_field = ""
                user.save(update_fields=[
                    "city", "email", "notes", "profile_completed",
                    "verification_status", "verification_rejection_reason", "verification_issue_field",
                ])
                if profile:
                    profile.district = cd.get("district", "")
                    profile.marital_status = cd.get("marital_status", "")
                    profile.current_residence = cd.get("current_residence", "")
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
                messages.success(request, "تم إكمال  بياناتك بنجاح! حسابك الآن قيد المراجعة والتوثيق لدى فريق الدعم.")
                return redirect("accounts:profile_detail", username=user.username)
        else:
            initial = {
                "city": user.city,
                "email": user.email,
                "notes": user.notes or (profile.notes if profile else ""),
                "district": profile.district if profile else "",
                "marital_status": profile.marital_status if profile else "",
                "current_residence": profile.current_residence if profile else "",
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
        if request.method == "POST":
            form = ShopCompleteProfileForm(
                request.POST, request.FILES,
                require_id_image=require_id, require_email=require_email,
            )
            if form.is_valid():
                cd = form.cleaned_data
                if cd.get("email"):
                    user.email = cd["email"].strip()
                user.notes = cd.get("notes", "")
                user.profile_completed = True
                user.verification_status = User.VerificationStatus.PENDING
                user.verification_rejection_reason = ""
                user.verification_issue_field = ""
                user.save(update_fields=[
                    "email", "notes", "profile_completed",
                    "verification_status", "verification_rejection_reason", "verification_issue_field",
                ])
                if profile:
                    profile.description = cd.get("description", "")
                    profile.commercial_reg_no = cd.get("commercial_reg_no", "")
                    profile.notes = cd.get("notes", "")
                    if cd.get("id_image"):
                        profile.id_image = cd["id_image"]
                    profile.save()
                messages.success(request, "تم إكمال  بيانات محلك بنجاح! حسابك الآن قيد المراجعة والتوثيق لدى فريق الدعم.")
                return redirect("accounts:profile_detail", username=user.username)
        else:
            initial = {
                "email": user.email,
                "notes": user.notes or (profile.notes if profile else ""),
                "description": profile.description if profile else "",
                "commercial_reg_no": profile.commercial_reg_no if profile else "",
            }
            form = ShopCompleteProfileForm(
                initial=initial, require_id_image=require_id, require_email=require_email
            )

    elif role == User.Roles.INSTITUTION:
        profile = getattr(user, "institution_profile", None)
        require_id = not bool(profile and profile.id_image)
        if request.method == "POST":
            form = InstitutionCompleteProfileForm(
                request.POST, request.FILES,
                require_id_image=require_id, require_email=require_email,
            )
            if form.is_valid():
                cd = form.cleaned_data
                if cd.get("email"):
                    user.email = cd["email"].strip()
                user.notes = cd.get("notes", "")
                user.profile_completed = True
                user.verification_status = User.VerificationStatus.PENDING
                user.verification_rejection_reason = ""
                user.verification_issue_field = ""
                user.save(update_fields=[
                    "email", "notes", "profile_completed",
                    "verification_status", "verification_rejection_reason", "verification_issue_field",
                ])
                if profile:
                    profile.description = cd.get("description", "")
                    profile.commercial_reg_no = cd.get("commercial_reg_no", "")
                    profile.notes = cd.get("notes", "")
                    if cd.get("id_image"):
                        profile.id_image = cd["id_image"]
                    profile.save()
                messages.success(request, "تم إكمال  بيانات المؤسسة بنجاح! حسابك الآن قيد المراجعة والتوثيق لدى فريق الدعم.")
                return redirect("accounts:profile_detail", username=user.username)
        else:
            initial = {
                "email": user.email,
                "notes": user.notes or (profile.notes if profile else ""),
                "description": profile.description if profile else "",
                "commercial_reg_no": profile.commercial_reg_no if profile else "",
            }
            form = InstitutionCompleteProfileForm(
                initial=initial, require_id_image=require_id, require_email=require_email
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
        messages.info(request, "حسابك موثق  — البيانات الشخصية مغلقة , لا يمكن تعديلها.")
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


