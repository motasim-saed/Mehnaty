from django.contrib import messages
from django.contrib.auth.decorators import login_required
from django.shortcuts import get_object_or_404, redirect, render

from accounts.decorators import role_required

from .forms import ApplicationForm, JobForm
from .models import Application, Job
from .services import get_jobs_for_worker, job_match_for_worker


@login_required
def job_list(request):
    """العامل: وظائف تخصصه افتراضياً 🎯 — صاحب العمل: وظائفه فقط."""
    if request.user.is_worker():
        annotated = get_jobs_for_worker(request.user)
        # الافتراضي: تخصص العامل فقط — ?filter=all لعرض الكل
        matched_only = request.GET.get("filter", "matched") == "matched"
        matched_count = sum(1 for r in annotated if r["is_match"])
        total_count = len(annotated)
        if matched_only:
            annotated = [r for r in annotated if r["is_match"]]
        return render(
            request,
            "jobs/job_list.html",
            {
                "annotated": annotated,
                "jobs": [r["job"] for r in annotated],
                "matched_only": matched_only,
                "matched_count": matched_count,
                "total_count": total_count,
                "full_access": request.user.has_job_quota(),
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
        form = JobForm(request.POST, user=request.user)
        if form.is_valid():
            job = form.save(commit=False)
            job.shop_owner = request.user
            # النشاط من حساب صاحب العمل نفسه — لا يُختار في الفورم
            try:
                shop = request.user.shop_profile
            except Exception:
                shop = None
            if shop is not None and getattr(shop, "activity_id", None):
                job.activity = shop.activity
            job.save()
            messages.success(request, "تم نشر طلب الوظيفة — سيظهر الآن للعمال والأكاديميين المسجلين بنفس المهنة/التخصص. 🎯")
            return redirect("jobs:job_list")
    else:
        form = JobForm(user=request.user)
    return render(request, "jobs/job_form.html", {"form": form})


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
        app.job.status = Job.Status.DONE  # تم منح الوظيفة
        app.job.save()
        messages.success(request, "تم قبول العامل ومنح الوظيفة.")
    elif decision == "reject":
        app.status = Application.Status.REJECTED
        messages.info(request, "تم رفض التقديم.")
    app.save()
    return redirect("jobs:received_applications", pk=app.job.pk)
