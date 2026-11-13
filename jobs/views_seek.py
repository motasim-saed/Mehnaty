"""
طلب وظيفة مباشر من الشاشة الرئيسية / لوحة التحكم:
  1. اختيار نوع النشاط التجاري (مطاعم، مقاهي، محلات إلخ)
  2. اختيار الوظيفة الفرعية (مباشر، محاسب، معلم شاهي إلخ)
  3. اختيار المحلات / المؤسسات المتاحة (حسب النشاط والوظيفة الفرعية)
  4. إرسال الطلب — الطلب الأول مجاني، ثم بالاشتراكات
"""
import logging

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

logger = logging.getLogger(__name__)


@login_required
@role_required("worker")
def seek_job_step1(request):
    """عرض بطاقات الأنشطة والأنواع التجارية المطابقة لمهنة العامل لاختيارها ونشر الطلب."""
    if not request.user.is_verified():
        messages.warning(request, "حسابك قيد التوثيق — يجب اعتماد حسابك أولاً قبل طلب الوظائف.")
        return redirect("accounts:dashboard")

    has_quota = request.user.has_job_quota()
    subscription_info = request.user.get_subscription_details()

    from .services import get_activities_for_worker, get_institution_types_for_worker

    annotated = get_activities_for_worker(request.user)
    matched = [a for a in annotated if a["is_matched"]]
    others = [a for a in annotated if not a["is_matched"]]
    inst_annotated = get_institution_types_for_worker(request.user)
    matched_inst = [a for a in inst_annotated if a["is_matched"]]
    others_inst = [a for a in inst_annotated if not a["is_matched"]]
    settings = PlatformSettings.get_settings()
    badge = request.user.get_subscription_badge()
    max_selections = settings.max_shop_selections

    worker_profile = getattr(request.user, "worker_profile", None)
    from .services import worker_academic_terms, worker_profession_names
    worker_terms = worker_profession_names(worker_profile) + worker_academic_terms(worker_profile)

    return render(request, "jobs/seek_step1.html", {
        "matched": matched,
        "others": others,
        "activities": [a["activity"] for a in matched],
        "matched_inst": matched_inst,
        "others_inst": others_inst,
        "settings": settings,
        "max_selections": max_selections,
        "badge": badge,
        "worker_terms": worker_terms,
        "has_quota": has_quota,
        "subscription_info": subscription_info,
    })


@login_required
@role_required("worker")
def seek_job_step2(request, activity_id):
    """توجيه للخطوة الأولى مع تحديد النشاط مباشرة."""
    return redirect("jobs:seek_step1")


@login_required
@role_required("worker")
def seek_job_step3(request, activity_id, role_id):
    """توجيه للخطوة الأولى."""
    return redirect("jobs:seek_step1")


@login_required
@role_required("worker")
def seek_job_submit(request):
    """نشر الطلب الوظيفي المباشر للأنشطة والأنواع التجارية المحددة."""
    if request.method != "POST":
        return redirect("jobs:seek_step1")

    if not request.user.is_verified():
        messages.warning(request, "حسابك قيد التوثيق — يجب اعتماد حسابك أولاً.")
        return redirect("accounts:dashboard")

    city = request.POST.get("city", "").strip()
    notes = request.POST.get("notes", "").strip()
    qualification = request.POST.get("qualification", "").strip()

    # الأنشطة التجارية المختارة
    selected_activity_ids = request.POST.getlist("activity_ids")
    if not selected_activity_ids and request.POST.get("activity_id"):
        selected_activity_ids = [request.POST.get("activity_id")]

    # أنواع المؤسسات المختارة
    selected_inst_type_ids = request.POST.getlist("institution_type_ids")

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
    total_selections = len(selected_activity_ids) + len(selected_inst_type_ids)

    if max_selections > 0 and total_selections > max_selections:
        messages.error(
            request,
            f"يمكنك اختيار {max_selections} جهات كحد أقصى — لقد اخترت {total_selections}."
        )
        return redirect("jobs:seek_step1")

    # قصر الاختيارات على الأنشطة/الأنواع التي تطابق مهنة العامل حصراً
    from .services import get_activities_for_worker, get_institution_types_for_worker, get_matched_role_ids
    annotated = get_activities_for_worker(request.user)
    matched_ids = {str(a["activity"].pk) for a in annotated if a["is_matched"]}
    selected_activity_ids = [aid for aid in selected_activity_ids if str(aid) in matched_ids]

    inst_annotated = get_institution_types_for_worker(request.user)
    matched_inst_ids = {str(a["institution_type"].pk) for a in inst_annotated if a["is_matched"]}
    selected_inst_type_ids = [aid for aid in selected_inst_type_ids if str(aid) in matched_inst_ids]

    total_selections = len(selected_activity_ids) + len(selected_inst_type_ids)
    if total_selections == 0:
        messages.error(request, "يرجى تحديد نشاط تجاري أو مؤسسة تعليمية يطابق مهنتك أو تخصصك.")
        return redirect("jobs:seek_step1")

    worker_profile = getattr(request.user, "worker_profile", None)

    created_count = 0
    activity_names = []
    for act_id in selected_activity_ids:
        try:
            activity = ShopActivity.objects.get(pk=act_id, is_active=True)
            role_id = request.POST.get(f"role_id_{act_id}")
            activity_role = None
            if role_id:
                activity_role = ActivityRole.objects.filter(pk=role_id, activity=activity, is_active=True).first()
            if not activity_role and worker_profile:
                matched_role_ids = get_matched_role_ids(worker_profile, activity)
                if matched_role_ids:
                    activity_role = ActivityRole.objects.filter(pk=matched_role_ids[0]).first()
            if not activity_role:
                activity_role = activity.roles.filter(is_active=True).first()

            DirectJobSeekRequest.objects.create(
                user=request.user,
                activity=activity,
                activity_role=activity_role,
                city=city or request.user.city or "",
                qualification_or_skills=qualification,
                notes=notes,
                is_free_quota_used=not request.user.is_subscribed,
            )
            created_count += 1
            activity_names.append(activity.name)
        except Exception:
            logger.exception("تعذر إنشاء طلب وظيفة مباشر للنشاط %s", act_id)
            continue

    for it_id in selected_inst_type_ids:
        try:
            from accounts.models import InstitutionType
            inst_type = InstitutionType.objects.get(pk=it_id, is_active=True)
            role_id = request.POST.get(f"role_id_inst_{it_id}")
            activity_role = None
            if role_id:
                activity_role = ActivityRole.objects.filter(pk=role_id, institution_type=inst_type, is_active=True).first()
            if not activity_role:
                activity_role = inst_type.roles.filter(is_active=True).first()

            DirectJobSeekRequest.objects.create(
                user=request.user,
                target_institution_type=inst_type,
                activity_role=activity_role,
                city=city or request.user.city or "",
                qualification_or_skills=qualification,
                notes=notes,
                is_free_quota_used=not request.user.is_subscribed,
            )
            created_count += 1
            activity_names.append(inst_type.name)
        except Exception:
            logger.exception("تعذر إنشاء طلب وظيفة مباشر لنوع المؤسسة %s", it_id)
            continue

    # خصم من الرصيد مرة واحدة للعملية كاملة
    if created_count > 0:
        request.user.use_job_quota()

    messages.success(
        request,
        f"تم نشر طلب وظيفتك بنجاح لـ {created_count} جهة ({'، '.join(activity_names)})!"
        "سيصل لجميع المحلات والجهات المعتمدة في مدينتك."
    )
    return redirect("jobs:my_seek_requests")


@login_required
@role_required("worker")
def my_seek_requests(request):
    """عرض طلبات الوظيفة المباشرة الخاصة بالعامل + التقديمات على الوظائف المعلنة."""
    reqs = list(
        request.user.direct_job_requests.select_related(
            "activity", "activity_role", "target_shop", "target_institution", "target_institution_type"
        ).all()
    )
    apps = list(
        request.user.job_applications.select_related(
            "job",
            "job__activity",
            "job__activity_role",
            "job__shop_owner",
            "job__shop_owner__shop_profile",
            "job__shop_owner__institution_profile",
        ).order_by("-created_at")
    )

    user_city = request.user.city or ""
    for r in reqs:
        target_city = r.city or user_city
        r.display_city = target_city
        if r.activity_id:
            shop_qs = ShopProfile.objects.filter(
                activity=r.activity,
                user__verification_status="verified",
            ).select_related("user")
            if target_city:
                city_shops = shop_qs.filter(user__city=target_city)
                r.matching_shops = list(city_shops) if city_shops.exists() else list(shop_qs)
            else:
                r.matching_shops = list(shop_qs)
        else:
            r.matching_shops = []
        if getattr(r, "target_institution_type_id", None):
            from accounts.models import InstitutionProfile
            inst_qs = InstitutionProfile.objects.filter(
                institution_type=r.target_institution_type,
                user__verification_status="verified",
            ).select_related("user")
            if target_city:
                city_insts = inst_qs.filter(user__city=target_city)
                r.matching_institutions = list(city_insts) if city_insts.exists() else list(inst_qs)
            else:
                r.matching_institutions = list(inst_qs)
        else:
            r.matching_institutions = []

    badge = request.user.get_subscription_badge()
    subscription_info = request.user.get_subscription_details()

    return render(
        request, "jobs/my_seek_requests.html", {
            "reqs": reqs,
            "apps": apps,
            "badge": badge,
            "subscription_info": subscription_info,
        }
    )


@login_required
@role_required(["shop_owner", "institution"])
def seek_inbox(request):
    """صندوق وارد صاحب العمل: طلبات الباحثين التي تستهدف نشاطه — يقبل أو يرفض بعد مراجعة البروفايل."""
    from accounts.models import ShopProfile, InstitutionProfile
    sp = getattr(request.user, "shop_profile", None)
    ip = getattr(request.user, "institution_profile", None)
    roles = []
    if sp and getattr(sp, "activity_id", None):
        roles = [r.name for r in sp.activity.roles.filter(is_active=True)]
    elif ip and getattr(ip, "institution_type_id", None):
        roles = [r.name for r in ip.institution_type.roles.filter(is_active=True)]
    has_roles = bool(roles)
    inbox = get_seek_inbox_for_employer(request.user) if has_roles else []
    if has_roles:
        inbox = [it for it in inbox if (it["request"].activity_role and it["request"].activity_role.name in roles)]
    return render(request, "jobs/seek_inbox.html", {"inbox": inbox, "total": len(inbox), "has_roles": has_roles})


@login_required
@role_required(["shop_owner", "institution"])
def seek_decision(request, pk, decision):
    """قرار صاحب العمل على طلب باحث: تواصل / توظيف / إغلاق (رفض)."""
    from django.shortcuts import get_object_or_404

    req = get_object_or_404(DirectJobSeekRequest.objects.select_related("user", "user__worker_profile", "activity", "activity_role"), pk=pk)
    # تحقق أن الطلب يخص هذا صاحب العمل فعلاً (يظهر في صندوقه)
    inbox_ids = {item["request"].pk for item in get_seek_inbox_for_employer(request.user)}
    if req.pk not in inbox_ids:
        messages.error(request, "هذا الطلب غير موجه لنشاطك.")
        return redirect("jobs:seek_inbox")

    fields_to_update = ["status"]
    if decision == "contact":
        req.status = DirectJobSeekRequest.Status.CONTACTED
        if getattr(request.user, "shop_profile", None):
            req.target_shop = request.user.shop_profile
            fields_to_update.append("target_shop")
        elif getattr(request.user, "institution_profile", None):
            req.target_institution = request.user.institution_profile
            fields_to_update.append("target_institution")
        messages.success(request, f"تم فتح التواصل مع {req.user.display_name} — تواصل معه عبر بيانات ملفه.")
    elif decision == "hire":
        req.status = DirectJobSeekRequest.Status.HIRED
        if getattr(request.user, "shop_profile", None):
            req.target_shop = request.user.shop_profile
            fields_to_update.append("target_shop")
        elif getattr(request.user, "institution_profile", None):
            req.target_institution = request.user.institution_profile
            fields_to_update.append("target_institution")
        messages.success(request, f"تم توظيف {req.user.display_name} بنجاح!")
    elif decision == "close":
        req.status = DirectJobSeekRequest.Status.CLOSED
        messages.info(request, "تم إغلاق الطلب (رفض).")
    else:
        messages.error(request, "قرار غير معروف.")
        return redirect("jobs:seek_inbox")

    req.save(update_fields=fields_to_update)
    return redirect("jobs:seek_inbox")


def subscription_plans(request):
    """عرض باقات الاشتراك المتاحة — مفصولة تماماً بين الكوادر وأصحاب العمل مع تفاصيل الحساب."""
    settings = PlatformSettings.get_settings()
    plans = SubscriptionPlan.objects.filter(is_active=True)

    worker_plans = plans.filter(
        target_role__in=["all", "worker", "professional", "academic"]
    ).order_by("order", "price")

    employer_plans = plans.filter(
        target_role__in=["all", "employer", "shop_owner", "institution"]
    ).order_by("order", "price")

    subscription_info = None
    user_category = None
    if request.user.is_authenticated:
        subscription_info = request.user.get_subscription_details()
        if request.user.is_worker():
            user_category = "worker"
        else:
            user_category = "employer"
        active_tab = user_category
    else:
        tab_param = request.GET.get("tab")
        if tab_param in ("worker", "employer"):
            active_tab = tab_param
        else:
            active_tab = "worker"

    return render(
        request, "jobs/subscription_plans.html", {
            "settings": settings,
            "worker_plans": worker_plans,
            "employer_plans": employer_plans,
            "subscription_info": subscription_info,
            "user_category": user_category,
            "active_tab": active_tab,
        }
    )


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


@login_required
@role_required(["shop_owner", "institution"])
def seek_inbox_grouped(request):
    inbox = get_seek_inbox_for_employer(request.user)
    groups = {}
    for item in inbox:
        r = item["request"]
        key = r.activity_role.name if r.activity_role else (r.activity.name if r.activity else "عام")
        groups.setdefault(key, []).append(item)
    grouped = [{"role": k, "count": len(v), "items": v} for k, v in groups.items()]
    info = request.user.get_subscription_details()
    subscribed = bool(info.get("is_active") and info.get("has_quota"))
    return render(request, "jobs/seek_inbox_grouped.html", {
        "grouped": grouped, "total": len(inbox), "subscribed": subscribed, "info": info,
    })
