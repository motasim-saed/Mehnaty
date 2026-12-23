from datetime import timedelta

from django.contrib import messages
from django.contrib.auth.decorators import login_required
from django.shortcuts import get_object_or_404, redirect, render
from django.utils import timezone
from django.views.decorators.http import require_POST

from accounts.decorators import role_required

from .forms import ApplicationForm, JobForm
from .models import Application, Job
from .services import get_jobs_for_worker, job_match_for_worker


@login_required
def job_list(request):
    """
    - الأدمن: جميع الوظائف المنشورة في المشروع كامل مع تصنيف (الجديدة، تم التقديم لها، المغلقة، الكل).
    - العامل: وظائف تخصصه ومهنته فقط.
    - صاحب العمل: وظائفه فقط.
    """
    from accounts.models import City

    selected_city = request.GET.get("city", "").strip()
    cities = City.objects.filter(is_active=True)

    if request.user.is_staff or request.user.is_superuser:
        from django.db.models import Count, Q

        status_tab = request.GET.get("tab", "all").strip()
        q_search = request.GET.get("q", "").strip()

        base_jobs = Job.objects.select_related(
            "shop_owner",
            "shop_owner__shop_profile",
            "shop_owner__institution_profile",
            "activity",
            "activity_role",
            "profession_required",
        ).annotate(
            apps_count=Count("applications")
        ).order_by("-created_at")

        if selected_city:
            base_jobs = base_jobs.filter(
                Q(city=selected_city) | Q(city="", shop_owner__city=selected_city)
            )

        if q_search:
            base_jobs = base_jobs.filter(
                Q(title__icontains=q_search)
                | Q(description__icontains=q_search)
                | Q(city__icontains=q_search)
                | Q(district__icontains=q_search)
                | Q(activity_role__name__icontains=q_search)
                | Q(profession_required__name__icontains=q_search)
                | Q(shop_owner__full_name__icontains=q_search)
                | Q(shop_owner__username__icontains=q_search)
            )

        counts = base_jobs.aggregate(
            all=Count("id"),
            new=Count("id", filter=Q(status=Job.Status.OPEN, apps_count=0)),
            applied=Count("id", filter=Q(apps_count__gt=0) | Q(status=Job.Status.IN_PROGRESS)),
            closed=Count("id", filter=Q(status__in=[Job.Status.DONE, Job.Status.CLOSED, Job.Status.EXPIRED])),
        )

        if status_tab == "new":
            filtered_jobs = base_jobs.filter(status=Job.Status.OPEN, apps_count=0)
        elif status_tab == "applied":
            filtered_jobs = base_jobs.filter(Q(apps_count__gt=0) | Q(status=Job.Status.IN_PROGRESS))
        elif status_tab == "closed":
            filtered_jobs = base_jobs.filter(status__in=[Job.Status.DONE, Job.Status.CLOSED, Job.Status.EXPIRED])
        else:
            filtered_jobs = base_jobs

        from django.core.paginator import Paginator
        page_obj = Paginator(filtered_jobs, 20).get_page(request.GET.get("page"))

        return render(
            request,
            "jobs/job_list.html",
            {
                "is_admin_viewer": True,
                "jobs": page_obj,
                "page_obj": page_obj,
                "tab": status_tab,
                "counts": counts,
                "q": q_search,
                "cities": cities,
                "selected_city": selected_city,
            },
        )

    if request.user.is_worker():
        annotated = [r for r in get_jobs_for_worker(request.user) if r["is_match"]]
        if selected_city:
            annotated = [
                r for r in annotated
                if (r["job"].city or getattr(r["job"].shop_owner, "city", "")) == selected_city
            ]
        matched_count = len(annotated)
        from django.core.paginator import Paginator
        page_obj = Paginator(annotated, 20).get_page(request.GET.get("page"))
        subscription_info = request.user.get_subscription_details()
        return render(
            request,
            "jobs/job_list.html",
            {
                "annotated": page_obj,
                "jobs": [r["job"] for r in page_obj],
                "page_obj": page_obj,
                "matched_count": matched_count,
                "total_count": matched_count,
                "full_access": request.user.has_job_application_quota(),
                "subscription_info": subscription_info,
                "cities": cities,
                "selected_city": selected_city,
            },
        )
    jobs = request.user.posted_jobs.select_related("activity", "activity_role", "profession_required").all()
    if selected_city:
        from django.db.models import Q

        jobs = jobs.filter(Q(city=selected_city) | Q(city="", shop_owner__city=selected_city))
    from django.core.paginator import Paginator
    page_obj = Paginator(jobs, 20).get_page(request.GET.get("page"))
    return render(
        request,
        "jobs/job_list.html",
        {"jobs": page_obj, "page_obj": page_obj, "cities": cities, "selected_city": selected_city},
    )


def _assign_job_derived_fields(job, user):
    """تعبئة الحقول المشتقة للوظيفة من بيانات صاحب العمل والدور الوظيفي."""
    try:
        shop = user.shop_profile
    except Exception:
        shop = None
    if shop is not None and getattr(shop, "activity_id", None):
        job.activity = shop.activity

    if not job.city and getattr(user, "city", ""):
        job.city = user.city
    if not job.district and getattr(user, "district", ""):
        job.district = user.district

    if job.activity_role and not job.profession_required:
        from accounts.models import Profession
        from .services import normalize_ar
        role_norm = normalize_ar(job.activity_role.name)
        for p in Profession.objects.all():
            if normalize_ar(p.name) == role_norm:
                job.profession_required = p
                break

    if job.activity_role:
        if getattr(job.activity_role, "is_academic", False) or getattr(job.activity_role, "is_teaching", False):
            job.target_worker = Job.TargetWorker.ACADEMIC
        else:
            job.target_worker = Job.TargetWorker.PROFESSIONAL
    elif job.profession_required:
        job.target_worker = Job.TargetWorker.PROFESSIONAL


def _can_act_before_full_profile(user):
    """يسمح للمستخدم بالتصرف ضمن الحد المسموح بعد إنشاء الحساب مباشرة ما لم يكن مرفوضاً أو مكملاً لبياناته بانتظار التوثيق."""
    if user.is_verified():
        return True
    if user.is_rejected_verification():
        return False
    return not user.profile_completed


@login_required
@role_required(["shop_owner", "institution"])
def job_create(request):
    if not request.user.is_employer() and not request.user.is_staff and not request.user.is_superuser:
        messages.error(request, "فقط أصحاب المحلات والمؤسسات يمكنهم إنشاء وظائف.")
        return redirect("accounts:dashboard")

    if request.user.requires_complete_profile_for_action("job_post"):
        messages.warning(
            request,
            "لقد وصلت إلى الحد المسموح لنشر الوظائف قبل إكمال البيانات — يرجى إكمال بياناتك للمتابعة.",
        )
        return redirect("accounts:complete_profile")

    if not _can_act_before_full_profile(request.user):
        messages.warning(request, "حسابك قيد التوثيق والمراجعة — لا يمكنك نشر طلبات حتى يتم اعتماد توثيق حسابك من فريق الدعم.")
        return redirect("accounts:dashboard")

    if not request.user.can_post_job():
        messages.warning(
            request,
            "لقد استنفدت رصيدك من إعلانات الوظائف — يرجى  الاشتراك في إحدى باقات."
        )
        return redirect("jobs:subscription_plans")

    if request.method == "POST":
        kind = request.POST.get("kind", JobForm.KIND_STAFF)
        form = JobForm(request.POST, user=request.user, kind=kind)
        if form.is_valid():
            job = form.save(commit=False)
            job.shop_owner = request.user
            _assign_job_derived_fields(job, request.user)

            # حدود الباقة: مدة بقاء الإعلان + الحد الأقصى للمتقدمين
            validity_days = request.user.get_job_ad_validity_days()
            job.expires_at = (
                timezone.now() + timedelta(days=validity_days) if validity_days > 0 else None
            )
            job.max_applicants = request.user.get_max_job_applicants()

            job.save()
            request.user.use_job_post_quota()

            # إشعار الكوادر المطابقين للوظيفة في الخلفية بدون تأخير الاستجابة
            try:
                from accounts.services.notifications import notify_matching_workers_for_job_async
                notify_matching_workers_for_job_async(job.pk)
            except Exception:
                pass

            messages.success(request, "تم نشر طلب الوظيفة — سيظهر الآن للعمال والأكاديميين المسجلين بنفس المهنة/التخصص فقط.")
            return redirect("jobs:job_list")
    else:
        kind = request.GET.get("kind", JobForm.KIND_STAFF)
        form = JobForm(user=request.user, kind=kind)
    import json

    return render(request, "jobs/job_form.html", {
        "form": form,
        "teaching_map_json": json.dumps({str(k): v for k, v in form.teaching_map.items()}),
        "is_institution_owner": getattr(form, "owner_institution_type", None) is not None,
        "kind": form.kind,
        "is_edit": False,
    })


@login_required
@role_required(["shop_owner", "institution"])
def job_edit(request, pk):
    """تعديل الوظيفة — مسموح فقط لصاحب المحل أو المؤسسة الذي أنشأها."""
    job = get_object_or_404(Job, pk=pk)
    if not request.user.is_employer() or job.shop_owner_id != request.user.pk:
        messages.error(request, "غير مسموح لك بتعديل وظيفة لم تقم بإنشائها.")
        return redirect("jobs:job_detail", pk=job.pk)

    default_kind = (
        JobForm.KIND_TEACHER
        if getattr(job.activity_role, "is_teaching", False)
        else JobForm.KIND_STAFF
    )
    if request.method == "POST":
        kind = request.POST.get("kind", default_kind)
        form = JobForm(request.POST, instance=job, user=request.user, kind=kind)
        if form.is_valid():
            updated_job = form.save(commit=False)
            _assign_job_derived_fields(updated_job, request.user)
            updated_job.save()
            messages.success(request, "تم حفظ تعديلات الوظيفة بنجاح.")
            return redirect("jobs:job_detail", pk=updated_job.pk)
    else:
        kind = request.GET.get("kind", default_kind)
        form = JobForm(instance=job, user=request.user, kind=kind)

    import json
    return render(request, "jobs/job_form.html", {
        "form": form,
        "job": job,
        "teaching_map_json": json.dumps({str(k): v for k, v in form.teaching_map.items()}),
        "is_institution_owner": getattr(form, "owner_institution_type", None) is not None,
        "kind": form.kind,
        "is_edit": True,
    })


@login_required
@role_required(["shop_owner", "institution"])
def job_delete(request, pk):
    """أرشفة الوظيفة — مسموح فقط لصاحب المحل أو المؤسسة الذي أنشأها."""
    job = get_object_or_404(Job, pk=pk)
    if not request.user.is_employer() or job.shop_owner_id != request.user.pk:
        messages.error(request, "غير مسموح لك بأرشفة وظيفة لم تقم بإنشائها.")
        return redirect("jobs:job_detail", pk=job.pk)

    if request.method == "POST":
        job.status = Job.Status.EXPIRED
        job.expired_at = timezone.now()
        job.save(update_fields=["status", "expired_at"])
        messages.success(request, "تمت أرشفة الوظيفة بنجاح.")
        return redirect("jobs:job_list")
    return redirect("jobs:job_detail", pk=job.pk)


@login_required
def job_detail(request, pk):
    job = get_object_or_404(Job.objects.select_related("shop_owner", "shop_owner__shop_profile", "shop_owner__institution_profile", "activity", "activity_role", "profession_required"), pk=pk)
    if request.user != job.shop_owner:
        if request.user.requires_complete_profile_for_action("job_open", job):
            messages.warning(
                request,
                "لقد وصلت إلى الحد المسموح لفتح الوظائف قبل إكمال البيانات — يرجى إكمال بياناتك للمتابعة.",
            )
            return redirect("accounts:complete_profile")
    already_applied = (
        request.user.is_authenticated
        and request.user.is_worker()
        and job.applications.filter(worker=request.user).exists()
    )
    # العامل بلا رصيد/اشتراك: يرى نوع الوظيفة والمحافظة فقط — محجوب باقي التفاصيل والتقديم
    full_access = True
    match = None
    if request.user.is_authenticated and request.user.is_worker():
        profile = getattr(request.user, "worker_profile", None)
        score, is_match, reasons = job_match_for_worker(job, profile, getattr(request.user, "city", "") or "")
        match = {"score": score, "is_match": is_match, "reasons": reasons}
        full_access = request.user.has_job_application_quota()

    if request.user != job.shop_owner and full_access:
        request.user.record_opened_job(job)

    can_apply = (
        request.user.is_authenticated
        and request.user.is_worker()
        and _can_act_before_full_profile(request.user)
        and full_access
        and job.can_receive_applications
    )
    form = ApplicationForm()
    subscription_info = request.user.get_subscription_details() if request.user.is_authenticated else None

    return render(
        request,
        "jobs/job_detail.html",
        {
            "job": job,
            "already_applied": already_applied,
            "can_apply": can_apply,
            "form": form,
            "match": match,
            "full_access": full_access,
            "subscription_info": subscription_info,
            "is_full": job.is_applications_full,
            "remaining_slots": job.remaining_applications_slots,
            "can_receive": job.can_receive_applications,
        },
    )


@login_required
@role_required("worker")
def job_apply(request, pk):
    if request.user.requires_complete_profile_for_action("job_request"):
        messages.warning(
            request,
            "لقد وصلت إلى الحد المسموح لطلبات الوظائف قبل إكمال البيانات — يرجى إكمال بياناتك للمتابعة.",
        )
        return redirect("accounts:complete_profile")

    if not _can_act_before_full_profile(request.user):
        messages.warning(request, "حسابك قيد التوثيق والمراجعة — لا يمكنك التقديم على الوظائف حتى يتم اعتماد توثيق حسابك من فريق الدعم.")
        return redirect("accounts:dashboard")

    job = get_object_or_404(Job.objects.select_related("shop_owner", "shop_owner__shop_profile", "shop_owner__institution_profile", "activity", "activity_role", "profession_required"), pk=pk)
    if request.user != job.shop_owner:
        if request.user.requires_complete_profile_for_action("job_open", job):
            messages.warning(
                request,
                "لقد وصلت إلى الحد المسموح لفتح الوظائف قبل إكمال البيانات — يرجى إكمال بياناتك للمتابعة.",
            )
            return redirect("accounts:complete_profile")
        request.user.record_opened_job(job)

    # التحقق من أن الوظيفة تقبل التقديم ولم تكتمل الطلبات
    if not job.can_receive_applications:
        messages.warning(
            request,
            f"عذراً، تم إيقاف استقبال الطلبات لهذه الوظيفة لاكتمال الحد الأقصى من المتقدمين ({job.max_applicants} طلبات)."
        )
        return redirect("jobs:job_detail", pk=pk)

    # التحقق من توفر رصيد أو اشتراك
    if not request.user.has_job_application_quota():
        messages.warning(
            request,
            "لقد استنفدت رصيدك المجاني — يرجى  الاشتراك في باقات مِهنَتي للتقديم على الوظائف."
        )
        return redirect("jobs:subscription_plans")

    if job.applications.filter(worker=request.user).exists():
        messages.warning(request, "لقد قدمت على هذه الوظيفة مسبقاً.")
        return redirect("jobs:job_detail", pk=pk)

    if request.method == "POST":
        form = ApplicationForm(request.POST)
        if form.is_valid():
            app = form.save(commit=False)
            app.job = job
            app.worker = request.user
            app.save()

            # إشعار صاحب العمل بوجود متقدم جديد
            try:
                from accounts.services.notifications import notify_employer_new_applicant
                notify_employer_new_applicant(app)
            except Exception:
                pass

            # خصم وظيفة واحدة من رصيد الفتح/التقديم أو تسجيلها بالاشتراك
            request.user.use_job_application_quota()

            # إذا اكتملت الطلبات، تحويل حالة الوظيفة إلى معلقة تلقائياً
            if job.is_applications_full and job.status == Job.Status.OPEN:
                job.status = Job.Status.SUSPENDED
                job.save(update_fields=["status"])

            messages.success(request, "تم إرسال تقديمك بنجاح! سيصل طلبك مباشرة إلى صاحب العمل.")
            return redirect("jobs:my_applications")
    return redirect("jobs:job_detail", pk=pk)


@login_required
@role_required("worker")
def my_applications(request):
    from django.urls import reverse
    return redirect(f"{reverse('jobs:my_seek_requests')}?tab=apps")


@login_required
@role_required(["shop_owner", "institution"])
def received_applications(request, pk):
    job = get_object_or_404(Job.objects.select_related("shop_owner", "shop_owner__shop_profile", "shop_owner__institution_profile", "activity", "activity_role", "profession_required"), pk=pk, shop_owner=request.user)
    apps = list(job.applications.select_related("worker", "worker__worker_profile").all())
    full_access = request.user.has_full_directory_access()
    # الأنسب لمهنة الوظيفة أولاً — نفس محرك المطابقة
    scored = []
    for app in apps:
        profile = getattr(app.worker, "worker_profile", None)
        score, is_match, reasons = job_match_for_worker(job, profile, getattr(app.worker, "city", "") or "")
        scored.append({"app": app, "score": score, "is_match": is_match, "reasons": reasons})
    scored.sort(key=lambda r: (-r["score"], -r["app"].created_at.timestamp()))
    from django.core.paginator import Paginator
    page_obj = Paginator(scored, 20).get_page(request.GET.get("page"))
    return render(
        request,
        "jobs/received_applications.html",
        {
            "job": job,
            "apps": [s["app"] for s in page_obj],
            "scored": page_obj,
            "page_obj": page_obj,
            "full_access": full_access,
        },
    )


@login_required
@role_required(["shop_owner", "institution"])
def employer_applicants(request):
    """كل التقديمات على وظائف الحساب الحالي فقط (بدون الطلبات المباشرة)."""
    base_qs = Application.objects.filter(job__shop_owner=request.user)
    counts = {
        "all": base_qs.count(),
        "pending": base_qs.filter(status=Application.Status.PENDING).count(),
        "accepted": base_qs.filter(status=Application.Status.ACCEPTED).count(),
        "rejected": base_qs.filter(status=Application.Status.REJECTED).count(),
    }
    status = request.GET.get("status", "all").strip()
    if status not in {"pending", "accepted", "rejected"}:
        status = "all"
    applications = base_qs.select_related(
        "job", "worker", "worker__worker_profile"
    ).order_by("-created_at")
    if status != "all":
        applications = applications.filter(status=status)
    from django.core.paginator import Paginator
    page_obj = Paginator(applications, 20).get_page(request.GET.get("page"))
    return render(
        request,
        "jobs/employer_applicants.html",
        {
            "applications": page_obj,
            "page_obj": page_obj,
            "counts": counts,
            "status": status,
            "full_access": request.user.has_full_directory_access(),
        },
    )


@login_required
@role_required(["shop_owner", "institution"])
@require_POST
def application_decision(request, pk, decision):
    app = get_object_or_404(Application.objects.select_related("job", "job__shop_owner", "worker", "worker__worker_profile"), pk=pk, job__shop_owner=request.user)
    if decision == "accept":
        app.status = Application.Status.ACCEPTED
        app.job.status = Job.Status.DONE # تم منح الوظيفة
        app.job.save()
        messages.success(request, "تم قبول العامل ومنح الوظيفة.")
    elif decision == "reject":
        app.status = Application.Status.REJECTED
        messages.info(request, "تم رفض التقديم.")
    app.save()

    # إشعار العامل بقرار القبول أو الاعتذار
    try:
        from accounts.services.notifications import notify_worker_application_decision
        notify_worker_application_decision(app, decision)
    except Exception:
        pass

    return redirect("jobs:received_applications", pk=app.job.pk)


@login_required
def live_job_status(request):
    """واجهة JSON لحالة الوظائف الحية (المقاعد المتبقية + الصلاحية الزمنية).

    تُستخدم لتحديث عداد كل وظيفة على حدة بدون إعادة تحميل الصفحة.
    """
    from django.db.models import Count
    from django.http import JsonResponse

    raw_ids = (request.GET.get("ids") or "").split(",")
    id_list = []
    for raw in raw_ids:
        raw = raw.strip()
        if raw.isdigit():
            id_list.append(int(raw))
        if len(id_list) >= 100:
            break

    now = timezone.now()
    jobs_qs = Job.objects.filter(pk__in=id_list, status=Job.Status.OPEN).annotate(_apps=Count("applications"))
    user = request.user
    if not (user.is_superuser or user.is_staff):
        if user.is_employer():
            jobs_qs = jobs_qs.filter(shop_owner=user)
        elif user.is_worker():
            if not user.has_job_application_quota():
                return JsonResponse({"ok": True, "jobs": {}})
        else:
            return JsonResponse({"ok": True, "jobs": {}})

    data = {}
    for job in jobs_qs:
        if user.is_worker() and not (user.is_superuser or user.is_staff):
            if user.is_blocked_by_verification_limit("job_open", job):
                continue
        count = getattr(job, "_apps", 0) or 0
        max_a = job.max_applicants or 0
        if max_a > 0:
            remaining = max(0, max_a - count)
            is_full = count >= max_a
        else:
            remaining = None
            is_full = False
        is_expired = bool(job.expires_at and job.expires_at < now)
        data[str(job.pk)] = {
            "applications_count": count,
            "max_applicants": max_a,
            "remaining_slots": remaining,
            "is_full": is_full,
            "is_expired": is_expired,
            "can_receive": job.status == Job.Status.OPEN and not is_full and not is_expired,
            "status_display": job.effective_status_display,
            "expires_at": job.expires_at.isoformat() if job.expires_at else None,
        }
    return JsonResponse({"ok": True, "jobs": data})

