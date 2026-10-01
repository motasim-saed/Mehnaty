from django.contrib import messages
from django.contrib.auth.decorators import login_required
from django.shortcuts import get_object_or_404, redirect, render

from accounts.decorators import role_required

from .forms import ApplicationForm, JobForm
from .models import Application, Job


@login_required
def job_list(request):
    """العامل يرى الوظائف المفتوحة، صاحب المحل يرى وظائفه فقط."""
    if request.user.is_worker():
        jobs = Job.objects.filter(status=Job.Status.OPEN).select_related("shop_owner")
    else:
        jobs = request.user.posted_jobs.all()
    return render(request, "jobs/job_list.html", {"jobs": jobs})


@login_required
@role_required("shop_owner")
def job_create(request):
    if request.method == "POST":
        form = JobForm(request.POST)
        if form.is_valid():
            job = form.save(commit=False)
            job.shop_owner = request.user
            job.save()
            messages.success(request, "تم نشر طلب الوظيفة بنجاح.")
            return redirect("jobs:job_list")
    else:
        form = JobForm()
    return render(request, "jobs/job_form.html", {"form": form})


@login_required
def job_detail(request, pk):
    job = get_object_or_404(Job, pk=pk)
    # صاحب محل لا يرى وظائف محل آخر؟ يسمح لكن الأفضل تقييد التقديم للعمال فقط
    already_applied = (
        request.user.is_authenticated
        and request.user.is_worker()
        and job.applications.filter(worker=request.user).exists()
    )
    form = ApplicationForm()
    return render(
        request,
        "jobs/job_detail.html",
        {"job": job, "already_applied": already_applied, "form": form},
    )


@login_required
@role_required("worker")
def job_apply(request, pk):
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
@role_required("shop_owner")
def received_applications(request, pk):
    job = get_object_or_404(Job, pk=pk, shop_owner=request.user)
    apps = job.applications.select_related("worker").all()
    return render(request, "jobs/received_applications.html", {"job": job, "apps": apps})


@login_required
@role_required("shop_owner")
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
