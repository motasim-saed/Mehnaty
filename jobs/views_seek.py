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

    from .services import worker_academic_terms, worker_matching_role_ids, worker_profession_names

    worker_profile = getattr(request.user, "worker_profile", None)
    user_city = (request.user.city or "").strip()
    matching_role_ids = worker_matching_role_ids(worker_profile)

    # المحلات المعتمدة المرتبطة بوظائف فرعية مطابقة لملف المستخدم فقط
    shop_cards = []
    if matching_role_ids:
        shops = (
            ShopProfile.objects.filter(
                user__verification_status="verified",
                roles__id__in=matching_role_ids,
                roles__is_active=True,
            )
            .select_related("user", "activity")
            .prefetch_related("roles")
            .distinct()
        )
        for shop in shops:
            roles = [r for r in shop.roles.all() if r.is_active and r.pk in matching_role_ids]
            if not roles:
                continue
            shop_cards.append({"shop": shop, "roles": roles})
        shop_cards.sort(
            key=lambda entry: (
                0 if user_city and (entry["shop"].user.city or "").strip() == user_city else 1,
                entry["shop"].shop_name,
            )
        )

    # المؤسسات التعليمية المعتمدة المرتبطة بوظائف فرعية مطابقة فقط
    institution_cards = []
    if matching_role_ids:
        institutions = (
            InstitutionProfile.objects.filter(
                user__verification_status="verified",
                roles__id__in=matching_role_ids,
                roles__is_active=True,
            )
            .select_related("user", "institution_type")
            .prefetch_related("roles")
            .distinct()
        )
        for institution in institutions:
            roles = [
                r for r in institution.roles.all() if r.is_active and r.pk in matching_role_ids
            ]
            if not roles:
                continue
            institution_cards.append({"institution": institution, "roles": roles})
        institution_cards.sort(
            key=lambda entry: (
                0
                if user_city and (entry["institution"].user.city or "").strip() == user_city
                else 1,
                entry["institution"].institution_name,
            )
        )

    settings = PlatformSettings.get_settings()
    badge = request.user.get_subscription_badge()
    max_selections = settings.max_shop_selections

    worker_terms = worker_profession_names(worker_profile) + worker_academic_terms(worker_profile)

    return render(request, "jobs/seek_step1.html", {
        "shop_cards": shop_cards,
        "institution_cards": institution_cards,
        "settings": settings,
        "max_selections": max_selections,
        "badge": badge,
        "worker_terms": worker_terms,
        "has_quota": has_quota,
        "subscription_info": subscription_info,
        "employers_total": len(shop_cards) + len(institution_cards),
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

    # أزواج (محل/مؤسسة : وظيفة فرعية) المختارة من الشاشة الجديدة
    def _parse_pairs(field_name):
        pairs = []
        for raw in request.POST.getlist(field_name):
            parts = str(raw).split(":", 1)
            if len(parts) == 2 and parts[0].isdigit() and parts[1].isdigit():
                pairs.append((int(parts[0]), int(parts[1])))
        return list(dict.fromkeys(pairs))

    shop_role_pairs = _parse_pairs("shop_role_pairs")
    institution_role_pairs = _parse_pairs("institution_role_pairs")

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
    unique_employers = {("shop", sid) for sid, _ in shop_role_pairs}
    unique_employers.update(("inst", iid) for iid, _ in institution_role_pairs)
    total_selections = (
        len(selected_activity_ids) + len(selected_inst_type_ids) + len(unique_employers)
    )

    if max_selections > 0 and total_selections > max_selections:
        messages.error(
            request,
            f"يمكنك اختيار {max_selections} جهات كحد أقصى — لقد اخترت {total_selections}."
        )
        return redirect("jobs:seek_step1")

    # التحقق من أن الجهات المختارة مفعّلة فعلاً (نسمح بالمطابقات وغير المطابقات
    # حتى يستطيع الأكاديمي إيصال طلبه لأي مؤسسة/نشاط يراه مناسباً).
    active_activity_ids = set(
        ShopActivity.objects.filter(
            pk__in=selected_activity_ids, is_active=True
        ).values_list("pk", flat=True)
    )
    selected_activity_ids = [
        aid for aid in selected_activity_ids if str(aid).isdigit() and int(aid) in active_activity_ids
    ]

    from accounts.models import InstitutionType

    active_inst_type_ids = set(
        InstitutionType.objects.filter(
            pk__in=selected_inst_type_ids, is_active=True
        ).values_list("pk", flat=True)
    )
    selected_inst_type_ids = [
        aid for aid in selected_inst_type_ids if str(aid).isdigit() and int(aid) in active_inst_type_ids
    ]

    total_selections = (
        len(selected_activity_ids)
        + len(selected_inst_type_ids)
        + len(shop_role_pairs)
        + len(institution_role_pairs)
    )
    if total_selections == 0:
        messages.error(request, "يرجى تحديد محل أو مؤسسة ووظيفة مناسبة واحدة على الأقل.")
        return redirect("jobs:seek_step1")

    worker_profile = getattr(request.user, "worker_profile", None)
    from .services import (
        get_matched_institution_role_ids,
        get_matched_role_ids,
        worker_matching_role_ids,
    )

    worker_role_ids = worker_matching_role_ids(worker_profile)

    created_count = 0
    activity_names = []

    # المحلات المحددة: طلب مباشر لصاحب المحل بوظيفة مرتبطة به ومطابقة لملف المستخدم فقط
    for shop_id, role_id in shop_role_pairs:
        try:
            shop = ShopProfile.objects.select_related("activity").get(
                pk=shop_id, user__verification_status="verified"
            )
        except ShopProfile.DoesNotExist:
            continue
        if role_id not in worker_role_ids:
            continue
        role = shop.roles.filter(pk=role_id, is_active=True).first()
        if role is None:
            continue
        try:
            DirectJobSeekRequest.objects.create(
                user=request.user,
                activity=shop.activity,
                activity_role=role,
                target_shop=shop,
                city=city or request.user.city or "",
                qualification_or_skills=qualification,
                notes=notes,
                is_free_quota_used=not request.user.is_subscribed,
            )
            created_count += 1
            activity_names.append(f"{shop.shop_name} — {role.name}")
        except Exception:
            logger.exception("تعذر إنشاء طلب وظيفة مباشر للمحل %s", shop_id)

    # المؤسسات التعليمية المحددة: طلب مباشر للمؤسسة بوظيفة فرعية مطابقة فقط
    for inst_id, role_id in institution_role_pairs:
        try:
            institution = InstitutionProfile.objects.select_related("institution_type").get(
                pk=inst_id, user__verification_status="verified"
            )
        except InstitutionProfile.DoesNotExist:
            continue
        if role_id not in worker_role_ids:
            continue
        role = institution.roles.filter(pk=role_id, is_active=True).first()
        if role is None:
            continue
        try:
            DirectJobSeekRequest.objects.create(
                user=request.user,
                target_institution=institution,
                target_institution_type=institution.institution_type,
                activity_role=role,
                city=city or request.user.city or "",
                qualification_or_skills=qualification,
                notes=notes,
                is_free_quota_used=not request.user.is_subscribed,
            )
            created_count += 1
            activity_names.append(f"{institution.institution_name} — {role.name}")
        except Exception:
            logger.exception("تعذر إنشاء طلب وظيفة مباشر للمؤسسة %s", inst_id)
    for act_id in selected_activity_ids:
        try:
            activity = ShopActivity.objects.get(pk=act_id, is_active=True)
            role_id = request.POST.get(f"role_id_{act_id}")
            activity_role = activity.all_active_roles().filter(pk=role_id).first() if role_id else None
            if worker_profile is not None:
                matched_role_ids = get_matched_role_ids(worker_profile, activity)
                if not matched_role_ids:
                    continue
                if activity_role is None or activity_role.pk not in matched_role_ids:
                    activity_role = ActivityRole.objects.filter(pk=matched_role_ids[0]).first()
            elif activity_role is None:
                activity_role = activity.all_active_roles().first()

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
            activity_role = inst_type.all_active_roles().filter(pk=role_id).first() if role_id else None
            if worker_profile is not None:
                matched_role_ids = get_matched_institution_role_ids(worker_profile, inst_type)
                if not matched_role_ids:
                    continue
                if activity_role is None or activity_role.pk not in matched_role_ids:
                    activity_role = ActivityRole.objects.filter(pk=matched_role_ids[0]).first()
            elif activity_role is None:
                activity_role = inst_type.all_active_roles().first()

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
    if created_count == 0:
        messages.error(request, "لم يتم إنشاء أي طلب — تأكد من اختيار وظيفة تناسب ملفك الشخصي.")
        return redirect("jobs:seek_step1")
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
        if r.target_shop_id:
            r.matching_shops = [r.target_shop]
        elif r.activity_id:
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
        if r.target_institution_id:
            r.matching_institutions = [r.target_institution]
        elif getattr(r, "target_institution_type_id", None):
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
    if sp:
        role_qs = sp.roles.filter(is_active=True)
        if not role_qs.exists() and getattr(sp, "activity_id", None):
            role_qs = sp.activity.all_active_roles()
        roles = [r.name for r in role_qs]
    elif ip:
        role_qs = ip.roles.filter(is_active=True)
        if not role_qs.exists() and getattr(ip, "institution_type_id", None):
            role_qs = ip.institution_type.all_active_roles()
        roles = [r.name for r in role_qs]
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
    """API: جلب الوظائف الفرعية لنشاط معين (FK + M2M) (AJAX)."""
    from accounts.models import ShopActivity

    activity = ShopActivity.objects.filter(pk=activity_id).first()
    if activity is None:
        return JsonResponse([], safe=False)
    roles = activity.all_active_roles().values("id", "name", "icon", "is_academic", "description")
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
