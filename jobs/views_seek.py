"""
طلب وظيفة مباشر من الشاشة الرئيسية / لوحة التحكم:
  1. اختيار نوع النشاط التجاري (مطاعم، مقاهي، محلات إلخ)
  2. اختيار الوظيفة الفرعية (مباشر، محاسب، معلم شاهي إلخ)
  3. اختيار المحلات / المؤسسات المتاحة (حسب النشاط والوظيفة الفرعية)
  4. إرسال الطلب — الطلب الأول مجاني، ثم بالاشتراكات
"""
from django.contrib import messages
from django.contrib.auth.decorators import login_required
from django.http import JsonResponse
from django.shortcuts import get_object_or_404, redirect, render

from accounts.decorators import role_required
from accounts.models import (
    ActivityRole,
    InstitutionProfile,
    PlatformSettings,
    ShopActivity,
    ShopProfile,
    SubscriptionPlan,
)

from .models import DirectJobSeekRequest
from .services import get_seek_inbox_for_employer


@login_required
@role_required("worker")
def seek_job_step1(request):
    """الخطوة 1: جميع الأماكن (الأنشطة) — تخصص العامل أولاً ثم البقية.

    يعرض كل نشاط مفعّل: الذي توجد في وظائفه الفرعية مهنة العامل أو
    تخصصه يظهر أولاً بشارة 🎯، وبقية الأنشطة بعدها ليختار منها العامل
    أي جهة تناسب وظائفها الفرعية مهنته — مهنياً كان أو متعلماً.
    """
    if not request.user.is_verified():
        messages.warning(request, "حسابك قيد التوثيق — يجب اعتماد حسابك أولاً قبل طلب الوظائف.")
        return redirect("accounts:dashboard")

    # بوابة الطلب: مشترك أو رصيد مجاني — وإلا رسالة توجيه للاشتراك
    if not request.user.has_job_quota():
        messages.warning(request, "رصيد طلباتك انتهى — اشترك في إحدى الباقات لمواصلة التقديم على الوظائف. ⚡")
        return redirect("jobs:subscription_plans")

    from .services import get_activities_for_worker

    annotated = get_activities_for_worker(request.user)
    matched = [a for a in annotated if a["is_matched"]]
    others = [a for a in annotated if not a["is_matched"]]
    settings = PlatformSettings.get_settings()
    badge = request.user.get_subscription_badge()

    # مصطلحات العامل لعرضها كتلميح (مهنه / تخصصاته)
    worker_profile = getattr(request.user, "worker_profile", None)
    from .services import worker_academic_terms, worker_profession_names
    worker_terms = worker_profession_names(worker_profile) + worker_academic_terms(worker_profile)

    return render(request, "jobs/seek_step1.html", {
        "annotated": annotated,
        "matched": matched,
        "others": others,
        "activities": [a["activity"] for a in annotated],
        "settings": settings,
        "badge": badge,
        "worker_terms": worker_terms,
    })


@login_required
@role_required("worker")
def seek_job_step2(request, activity_id):
    """الخطوة 2: اختيار الوظيفة الفرعية من النشاط المحدد."""
    if not request.user.is_verified():
        messages.warning(request, "حسابك قيد التوثيق — يجب اعتماد حسابك أولاً قبل طلب الوظائف.")
        return redirect("accounts:dashboard")

    activity = get_object_or_404(ShopActivity, pk=activity_id, is_active=True)
    roles = list(activity.roles.filter(is_active=True))

    # أدوار تخصص العامل أولاً 🎯 ثم البقية
    from .services import get_matched_role_ids

    worker_profile = getattr(request.user, "worker_profile", None)
    is_academic = worker_profile and worker_profile.is_academic()
    matched_ids = set(get_matched_role_ids(worker_profile, activity))
    roles.sort(key=lambda r: (0 if r.pk in matched_ids else 1, r.name))

    from .services import worker_academic_terms, worker_profession_names
    worker_terms = worker_profession_names(worker_profile) + worker_academic_terms(worker_profile)

    return render(request, "jobs/seek_step2.html", {
        "activity": activity,
        "roles": roles,
        "matched_role_ids": matched_ids,
        "is_academic": is_academic,
        "badge": request.user.get_subscription_badge(),
        "worker_terms": worker_terms,
    })


@login_required
@role_required("worker")
def seek_job_step3(request, activity_id, role_id):
    """الخطوة 3: اختيار المحلات / المؤسسات المتاحة حسب النشاط والوظيفة الفرعية.

    - يعرض المحلات التي نشاطها يطابق النشاط المختار
    - العامل يختار عدداً محدداً من المحلات (يحدده الأدمن من PlatformSettings)
    - لو العدد = 0 فلا يوجد حد
    """
    if not request.user.is_verified():
        messages.warning(request, "حسابك قيد التوثيق — يجب اعتماد حسابك أولاً قبل طلب الوظائف.")
        return redirect("accounts:dashboard")

    if not request.user.has_job_quota():
        messages.warning(request, "رصيد طلباتك انتهى — اشترك في إحدى الباقات لمواصلة التقديم على الوظائف. ⚡")
        return redirect("jobs:subscription_plans")

    activity = get_object_or_404(ShopActivity, pk=activity_id, is_active=True)
    activity_role = get_object_or_404(ActivityRole, pk=role_id, activity=activity, is_active=True)
    settings = PlatformSettings.get_settings()
    max_selections = settings.max_shop_selections

    # جلب المحلات التي نشاطها = النشاط المختار
    shops = ShopProfile.objects.filter(
        activity=activity,
        user__verification_status="verified",
    ).select_related("user")

    # جلب المؤسسات (لو الدور أكاديمي)
    institutions = []
    if activity_role.is_academic:
        institutions = list(InstitutionProfile.objects.filter(
            user__verification_status="verified",
        ).select_related("user", "institution_type"))

    worker_profile = getattr(request.user, "worker_profile", None)
    from .services import worker_academic_terms, worker_profession_names
    worker_terms = worker_profession_names(worker_profile) + worker_academic_terms(worker_profile)

    return render(request, "jobs/seek_step3.html", {
        "activity": activity,
        "activity_role": activity_role,
        "shops": shops,
        "institutions": institutions,
        "max_selections": max_selections,
        "badge": request.user.get_subscription_badge(),
        "worker_terms": worker_terms,
        "settings": settings,
    })


@login_required
@role_required("worker")
def seek_job_submit(request):
    """الخطوة 4: إرسال الطلب الوظيفي المباشر مع اختيار المحلات."""
    if request.method != "POST":
        return redirect("jobs:seek_step1")

    if not request.user.is_verified():
        messages.warning(request, "حسابك قيد التوثيق — يجب اعتماد حسابك أولاً.")
        return redirect("accounts:dashboard")

    activity_id = request.POST.get("activity_id")
    role_id = request.POST.get("role_id")
    city = request.POST.get("city", "").strip()
    notes = request.POST.get("notes", "").strip()
    qualification = request.POST.get("qualification", "").strip()

    # المحلات والمؤسسات المختارة
    selected_shop_ids = request.POST.getlist("shop_ids")
    selected_institution_ids = request.POST.getlist("institution_ids")

    activity = get_object_or_404(ShopActivity, pk=activity_id, is_active=True)
    activity_role = None
    if role_id:
        activity_role = get_object_or_404(ActivityRole, pk=role_id, activity=activity, is_active=True)

    # فحص الرصيد / الاشتراك
    if not request.user.has_job_quota():
        messages.warning(
            request,
            "لقد استنفدت رصيدك المجاني — يرجى الاشتراك في إحدى الباقات للاستمرار في التقديم على الوظائف."
        )
        return redirect("jobs:subscription_plans")

    # فحص الحد الأقصى للاختيارات
    settings = PlatformSettings.get_settings()
    max_selections = settings.max_shop_selections
    total_selections = len(selected_shop_ids) + len(selected_institution_ids)

    if max_selections > 0 and total_selections > max_selections:
        messages.error(
            request,
            f"يمكنك اختيار {max_selections} جهة/محل كحد أقصى — لقد اخترت {total_selections}."
        )
        return redirect("jobs:seek_step3", activity_id=activity_id, role_id=role_id)

    if total_selections == 0:
        messages.error(request, "يرجى اختيار محل أو جهة واحدة على الأقل.")
        return redirect("jobs:seek_step3", activity_id=activity_id, role_id=role_id)

    # إنشاء طلب لكل محل مختار
    created_count = 0
    for shop_id in selected_shop_ids:
        try:
            shop = ShopProfile.objects.get(pk=shop_id)
            DirectJobSeekRequest.objects.create(
                user=request.user,
                activity=activity,
                activity_role=activity_role,
                target_shop=shop,
                city=city or request.user.city,
                qualification_or_skills=qualification,
                notes=notes,
                is_free_quota_used=not request.user.is_subscribed,
            )
            created_count += 1
        except (ShopProfile.DoesNotExist, Exception):
            continue

    # إنشاء طلب لكل مؤسسة مختارة
    for inst_id in selected_institution_ids:
        try:
            institution = InstitutionProfile.objects.get(pk=inst_id)
            DirectJobSeekRequest.objects.create(
                user=request.user,
                activity=activity,
                activity_role=activity_role,
                target_institution=institution,
                city=city or request.user.city,
                qualification_or_skills=qualification,
                notes=notes,
                is_free_quota_used=not request.user.is_subscribed,
            )
            created_count += 1
        except (InstitutionProfile.DoesNotExist, Exception):
            continue

    # خصم من الرصيد (مرة واحدة بغض النظر عن عدد المحلات)
    if created_count > 0:
        request.user.use_job_quota()

    role_name = activity_role.name if activity_role else activity.name
    messages.success(
        request,
        f"تم إرسال طلبك لوظيفة «{role_name}» إلى {created_count} جهة بنجاح! سيتم عرضه لأصحاب المحلات المختارة. 🎉"
    )
    return redirect("jobs:my_seek_requests")


@login_required
@role_required("worker")
def my_seek_requests(request):
    """عرض طلبات الوظيفة المباشرة الخاصة بالعامل."""
    reqs = request.user.direct_job_requests.select_related("activity", "activity_role").all()
    badge = request.user.get_subscription_badge()
    return render(request, "jobs/my_seek_requests.html", {"reqs": reqs, "badge": badge})


@login_required
@role_required(["shop_owner", "institution"])
def seek_inbox(request):
    """صندوق وارد صاحب العمل: طلبات الباحثين التي تستهدف نشاطه — يقبل أو يرفض بعد مراجعة البروفايل."""
    inbox = get_seek_inbox_for_employer(request.user)
    return render(request, "jobs/seek_inbox.html", {"inbox": inbox, "total": len(inbox)})


@login_required
@role_required(["shop_owner", "institution"])
def seek_decision(request, pk, decision):
    """قرار صاحب العمل على طلب باحث: تواصل / توظيف / إغلاق (رفض)."""
    from django.shortcuts import get_object_or_404

    req = get_object_or_404(DirectJobSeekRequest, pk=pk)
    # تحقق أن الطلب يخص هذا صاحب العمل فعلاً (يظهر في صندوقه)
    inbox_ids = {item["request"].pk for item in get_seek_inbox_for_employer(request.user)}
    if req.pk not in inbox_ids:
        messages.error(request, "هذا الطلب غير موجه لنشاطك.")
        return redirect("jobs:seek_inbox")
    if decision == "contact":
        req.status = DirectJobSeekRequest.Status.CONTACTED
        messages.success(request, f"تم فتح التواصل مع {req.user.display_name} — تواصل معه عبر بيانات ملفه. 📞")
    elif decision == "hire":
        req.status = DirectJobSeekRequest.Status.HIRED
        messages.success(request, f"تم توظيف {req.user.display_name} بنجاح! 🎉")
    elif decision == "close":
        req.status = DirectJobSeekRequest.Status.CLOSED
        messages.info(request, "تم إغلاق الطلب (رفض).")
    else:
        messages.error(request, "قرار غير معروف.")
        return redirect("jobs:seek_inbox")
    req.save(update_fields=["status"])
    return redirect("jobs:seek_inbox")


def subscription_plans(request):
    """عرض باقات الاشتراك المتاحة — مفتوح للجميع."""
    settings = PlatformSettings.get_settings()
    plans = SubscriptionPlan.objects.filter(is_active=True)

    worker_plans = plans.filter(target_role__in=["all", "worker"])
    employer_plans = plans.filter(target_role__in=["all", "employer"])

    badge = None
    if request.user.is_authenticated:
        badge = request.user.get_subscription_badge()

    return render(request, "jobs/subscription_plans.html", {
        "settings": settings,
        "worker_plans": worker_plans,
        "employer_plans": employer_plans,
        "badge": badge,
    })


@login_required
def api_get_roles(request, activity_id):
    """API: جلب الوظائف الفرعية لنشاط معين (AJAX)."""
    roles = ActivityRole.objects.filter(
        activity_id=activity_id, is_active=True
    ).values("id", "name", "icon", "is_academic", "description")
    return JsonResponse(list(roles), safe=False)


@login_required
def api_get_shops_for_activity(request, activity_id):
    """API: جلب المحلات المتاحة لنشاط معين (AJAX)."""
    shops = ShopProfile.objects.filter(
        activity_id=activity_id,
        user__verification_status="verified",
    ).select_related("user").values(
        "id", "shop_name", "user__city", "address", "user__full_name"
    )
    data = []
    for s in shops:
        data.append({
            "id": s["id"],
            "name": s["shop_name"],
            "city": s["user__city"] or "",
            "address": s["address"] or "",
            "type": "shop",
        })
    return JsonResponse(data, safe=False)

