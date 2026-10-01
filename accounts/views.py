from datetime import timedelta

from django.contrib import messages
from django.contrib.auth import login
from django.contrib.auth.decorators import login_required
from django.contrib.auth.views import LoginView, LogoutView
from django.shortcuts import get_object_or_404, redirect, render
from django.utils import timezone

from jobs.models import Application, Job

from .decorators import role_required
from .forms import ShopRegisterForm, WorkerRegisterForm
from .models import ShopProfile, User, WorkerProfile


# ---------- الشاشة الرئيسية (قبل تسجيل الدخول) ----------
def home(request):
    """شاشة تعريفية بالمنصة + بطائق إحصائيات أسبوعية (نصوص أساسية الآن)."""
    week_ago = timezone.now() - timedelta(days=7)

    stats = {
        # كم تم تقديم وظائف (طلبات منشورة هذا الأسبوع)
        "jobs_posted_week": Job.objects.filter(created_at__gte=week_ago).count(),
        # كم تم منح وظائف (طلبات مكتملة + تقديمات مقبولة هذا الأسبوع)
        "jobs_granted_week": (
            Job.objects.filter(status=Job.Status.DONE, updated_at__gte=week_ago).count()
            + Application.objects.filter(
                status=Application.Status.ACCEPTED, created_at__gte=week_ago
            ).count()
        ),
        # كم تم تسجيل محلات هذا الأسبوع
        "shops_registered_week": User.objects.filter(
            role=User.Roles.SHOP_OWNER, date_joined__gte=week_ago
        ).count(),
        # كم تم تسجيل عمال هذا الأسبوع
        "workers_registered_week": User.objects.filter(
            role=User.Roles.WORKER, date_joined__gte=week_ago
        ).count(),
    }
    return render(request, "home.html", {"stats": stats})


# ---------- التسجيل ----------
def register_choice(request):
    return render(request, "accounts/register_choice.html")


def register_worker(request):
    if request.method == "POST":
        form = WorkerRegisterForm(request.POST)
        if form.is_valid():
            user = form.save(commit=False)
            user.role = User.Roles.WORKER
            user.save()
            WorkerProfile.objects.create(
                user=user,
                profession=form.cleaned_data["profession"],
                experience_years=form.cleaned_data["experience_years"],
                bio=form.cleaned_data.get("bio", ""),
            )
            login(request, user)
            messages.success(request, "تم إنشاء حساب عامل بنجاح، أهلاً بك في مهنتي!")
            return redirect("accounts:dashboard")
    else:
        form = WorkerRegisterForm()
    return render(request, "accounts/register_worker.html", {"form": form})


def register_shop(request):
    if request.method == "POST":
        form = ShopRegisterForm(request.POST)
        if form.is_valid():
            user = form.save(commit=False)
            user.role = User.Roles.SHOP_OWNER
            user.save()
            ShopProfile.objects.create(
                user=user,
                shop_name=form.cleaned_data["shop_name"],
                activity_type=form.cleaned_data["activity_type"],
                address=form.cleaned_data.get("address", ""),
                description=form.cleaned_data.get("description", ""),
            )
            login(request, user)
            messages.success(request, "تم إنشاء حساب محل بنجاح، أهلاً بك في مهنتي!")
            return redirect("accounts:dashboard")
    else:
        form = ShopRegisterForm()
    return render(request, "accounts/register_shop.html", {"form": form})


class CustomLoginView(LoginView):
    template_name = "accounts/login.html"


# ---------- لوحة التحكم ----------
@login_required
def dashboard(request):
    if request.user.is_worker():
        # العامل يرى المحلات + الوظائف المفتوحة فقط
        recent_jobs = Job.objects.filter(status=Job.Status.OPEN)[:5]
        my_apps = request.user.job_applications.all()[:5]
        return render(
            request,
            "accounts/dashboard_worker.html",
            {"recent_jobs": recent_jobs, "my_apps": my_apps},
        )
    else:
        # صاحب المحل يرى العمال + وظائفه فقط
        my_jobs = request.user.posted_jobs.all()[:5]
        return render(request, "accounts/dashboard_shop.html", {"my_jobs": my_jobs})


# ---------- القوائم: كل حساب يرى الفئة المعاكسة فقط ----------
@login_required
@role_required("worker")
def shop_list(request):
    """العامل يرى قائمة المحلات فقط (لا يرى العمال)."""
    shops = ShopProfile.objects.select_related("user").all()
    return render(request, "accounts/shop_list.html", {"shops": shops})


@login_required
@role_required("shop_owner")
def worker_list(request):
    """صاحب المحل يرى قائمة العمال فقط (لا يرى المحلات)."""
    workers = WorkerProfile.objects.select_related("user").filter(user__role=User.Roles.WORKER)
    profession = request.GET.get("profession", "")
    city = request.GET.get("city", "")
    if profession:
        workers = workers.filter(profession__icontains=profession)
    if city:
        workers = workers.filter(user__city__icontains=city)
    return render(
        request, "accounts/worker_list.html", {"workers": workers}
    )


@login_required
def profile_detail(request, username):
    """عرض بروفايل: يمنع رؤية نفس الفئة (عامل لا يرى عامل، محل لا يرى محل)."""
    profile_user = get_object_or_404(User, username=username)
    if request.user.role == profile_user.role and request.user != profile_user:
        messages.error(request, "لا يمكنك عرض حسابات من نفس فئتك، فقط الفئة المعاكسة.")
        return redirect("accounts:dashboard")
    return render(request, "accounts/profile_detail.html", {"profile_user": profile_user})
