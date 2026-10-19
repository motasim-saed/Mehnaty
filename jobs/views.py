from django.contrib import messages
from django.contrib.auth.decorators import login_required
from django.shortcuts import get_object_or_404, redirect, render

from accounts.decorators import role_required

from .forms import ApplicationForm, JobForm
from .models import Application, Job
from .services import get_jobs_for_worker, job_match_for_worker


@login_required
def job_list(request):
    """العامل: وظائف تخصصه ومهنته فقط — صاحب العمل: وظائفه فقط."""
    if request.user.is_worker():
        annotated = [r for r in get_jobs_for_worker(request.user) if r["is_match"]]
        matched_count = len(annotated)
        subscription_info = request.user.get_subscription_details()
        return render(
            request,
            "jobs/job_list.html",
            {
                "annotated": annotated,
                "jobs": [r["job"] for r in annotated],
                "matched_count": matched_count,
                "total_count": matched_count,
                "full_access": request.user.has_job_quota(),
                "subscription_info": subscription_info,
            },
        )
    jobs = request.user.posted_jobs.all()
    return render(request, "jobs/job_list.html", {"jobs": jobs})


@login_required
@role_required(["shop_owner", "institution"])
def job_create(request):
    if not request.user.is_verified():
        messages.warning(request, "حسابك قيد التوثيق والمراجعة — لا يمكنك نشر طلبات حتى يتم اعتماد توثيق حسابك من فريق الدعم.")
        return redirect("accounts:dashboard")

    if request.method == "POST":
        kind = request.POST.get("kind", JobForm.KIND_STAFF)
        form = JobForm(request.POST, user=request.user, kind=kind)
        if form.is_valid():
            job = form.save(commit=False)
            job.shop_owner = request.user
            # النشاط من نشاط المحل نفسه — المؤسسات التعليمية بلا نشاط تجاري
            try:
                shop = request.user.shop_profile
            except Exception:
                shop = None
            if shop is not None and getattr(shop, "activity_id", None):
                job.activity = shop.activity

            # المدينة والمديرية تلقائياً من بيانات صاحب العمل إذا لم تُحدد
            if not job.city and getattr(request.user, "city", ""):
                job.city = request.user.city
            if not job.district and getattr(request.user, "district", ""):
                job.district = request.user.district

            # ربط المهنة المطلوبة تلقائياً مع جدول Profession إذا تطابقت مع مسمى الدور الشاغر
            if job.activity_role and not job.profession_required:
                from accounts.models import Profession
                from .services import normalize_ar
                role_norm = normalize_ar(job.activity_role.name)
                for p in Profession.objects.all():
                    if normalize_ar(p.name) == role_norm:
                        job.profession_required = p
                        break

            job.save()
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
    })


@login_required
def job_detail(request, pk):
    job = get_object_or_404(Job, pk=pk)
    already_applied = (
        request.user.is_authenticated
        and request.user.is_worker()
        and job.applications.filter(worker=request.user).exists()
    )
    can_apply = request.user.is_authenticated and request.user.is_worker() and request.user.is_verified()
    form = ApplicationForm()
    match = None
    # العامل بلا رصيد/اشتراك: الاسم والتخصص فقط — بلا تفاصيل ولا تقديم
    full_access = True
    if request.user.is_authenticated and request.user.is_worker():
        profile = getattr(request.user, "worker_profile", None)
        score, is_match, reasons = job_match_for_worker(job, profile, getattr(request.user, "city", "") or "")
        match = {"score": score, "is_match": is_match, "reasons": reasons}
        full_access = request.user.has_job_quota()

    subscription_info = request.user.get_subscription_details() if request.user.is_authenticated else None

    return render(
        request,
        "jobs/job_detail.html",
        {
            "job": job,
            "already_applied": already_applied,
            "can_apply": can_apply and full_access,
            "form": form,
            "match": match,
            "full_access": full_access,
            "subscription_info": subscription_info,
        },
    )


@login_required
@role_required("worker")
def job_apply(request, pk):
    if not request.user.is_verified():
        messages.warning(request, "حسابك قيد التوثيق والمراجعة — لا يمكنك التقديم على الوظائف حتى يتم اعتماد توثيق حسابك من فريق الدعم.")
        return redirect("accounts:dashboard")

    job = get_object_or_404(Job, pk=pk, status=Job.Status.OPEN)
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
            messages.success(request, "تم إرسال تقديمك بنجاح.")
            return redirect("jobs:my_applications")
    return redirect("jobs:job_detail", pk=pk)


@login_required
@role_required("worker")
def my_applications(request):
    apps = request.user.job_applications.select_related("job").all()
    return render(request, "jobs/my_applications.html", {"apps": apps})


@login_required
@role_required(["shop_owner", "institution"])
def received_applications(request, pk):
    job = get_object_or_404(Job, pk=pk, shop_owner=request.user)
    apps = list(job.applications.select_related("worker").all())
    # الأنسب لمهنة الوظيفة أولاً — نفس محرك المطابقة
    scored = []
    for app in apps:
        profile = getattr(app.worker, "worker_profile", None)
        score, is_match, reasons = job_match_for_worker(job, profile, getattr(app.worker, "city", "") or "")
        scored.append({"app": app, "score": score, "is_match": is_match, "reasons": reasons})
    scored.sort(key=lambda r: (-r["score"], -r["app"].created_at.timestamp()))
    return render(request, "jobs/received_applications.html", {"job": job, "apps": [s["app"] for s in scored], "scored": scored})


@login_required
@role_required(["shop_owner", "institution"])
def application_decision(request, pk, decision):
    app = get_object_or_404(Application, pk=pk, job__shop_owner=request.user)
    if decision == "accept":
        app.status = Application.Status.ACCEPTED
        app.job.status = Job.Status.DONE # تم منح الوظيفة
        app.job.save()
        messages.success(request, "تم قبول العامل ومنح الوظيفة.")
    elif decision == "reject":
        app.status = Application.Status.REJECTED
        messages.info(request, "تم رفض التقديم.")
    app.save()
    return redirect("jobs:received_applications", pk=app.job.pk)
