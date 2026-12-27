"""
طلب وظيفة مباشر من الشاشة الرئيسية / لوحة التحكم:
  1. اختيار نوع النشاط التجاري (مطاعم، مقاهي، محلات إلخ)
  2. اختيار الوظيفة الفرعية (مباشر، محاسب، معلم شاهي إلخ)
  3. اختيار المحلات / المؤسسات المتاحة (حسب النشاط والوظيفة الفرعية)
  4. إرسال الطلب — الطلب الأول مجاني، ثم بالاشتراكات
"""
import logging
import re
from datetime import timedelta

from django.contrib import messages
from django.contrib.auth.decorators import login_required
from django.db.models import Q
from django.http import JsonResponse
from django.shortcuts import get_object_or_404, redirect, render
from django.urls import reverse
from django.utils import timezone
from django.views.decorators.http import require_POST

from accounts.decorators import role_required
from accounts.models import (
    ActivityRole,
    InstitutionProfile,
    PaymentWallet,
    PlatformSettings,
    ReferralRecord,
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
    if request.user.requires_complete_profile_for_action("job_request"):
        messages.warning(
            request,
            "لقد وصلت إلى الحد المسموح لطلبات الوظائف قبل إكمال البيانات — يرجى إكمال بياناتك للمتابعة.",
        )
        return redirect("accounts:complete_profile")

    if not request.user.is_verified() and (request.user.is_rejected_verification() or request.user.profile_completed):
        messages.warning(request, "حسابك قيد التوثيق — يجب اعتماد حسابك أولاً قبل طلب الوظائف.")
        return redirect("accounts:dashboard")

    has_quota = request.user.has_seek_request_quota()
    subscription_info = request.user.get_subscription_details()

    import json
    from .services import (
        _role_direct_link_match,
        role_track,
        worker_academic_terms,
        worker_matched_term,
        worker_matching_role_ids_by_track,
        worker_profession_names,
        worker_terms_for_track,
    )

    worker_profile = getattr(request.user, "worker_profile", None)
    user_city = (request.user.city or "").strip()
    selected_city = (request.GET.get("city") or "").strip()

    from accounts.models import City

    cities = City.objects.filter(is_active=True)

    # فصل تام بين المسارين: المهنة والتخصص
    prof_terms = worker_profession_names(worker_profile, include_related=True)
    acad_terms = worker_academic_terms(worker_profile)
    available_tracks = []
    if prof_terms:
        available_tracks.append({"key": "professional", "label": "حسب مهنتي", "icon": "💼"})
    if acad_terms:
        available_tracks.append({"key": "academic", "label": "حسب تخصصي", "icon": "🎓"})

    default_track = "academic" if (worker_profile and worker_profile.is_academic()) else "professional"
    available_tracks.sort(key=lambda t: 0 if t["key"] == default_track else 1)
    requested_track = (request.GET.get("track") or "").strip()
    available_keys = [t["key"] for t in available_tracks]
    if requested_track in available_keys:
        selected_track = requested_track
    elif default_track in available_keys:
        selected_track = default_track
    elif available_keys:
        selected_track = available_keys[0]
    else:
        selected_track = default_track

    all_roles = list(
        ActivityRole.objects.filter(is_active=True)
        .only(
            "pk", "name", "is_academic", "is_teaching",
            "specialization_id", "profession_id", "skill_id",
            "activity_id", "institution_type_id",
        )
        .prefetch_related("skills", "skill_options", "professions", "specializations")
    )
    matched_by_track = worker_matching_role_ids_by_track(worker_profile, roles=all_roles)
    all_matched_ids = matched_by_track["professional"] | matched_by_track["academic"]

    shop_cards_by_track = {"professional": [], "academic": []}
    institution_cards_by_track = {"professional": [], "academic": []}

    if all_matched_ids:
        from django.db.models import Q
        from .services import is_employer_visible_for_seek

        unverified_limit = int(
            getattr(PlatformSettings.get_settings(), "unverified_employer_max_requests", 0) or 0
        )

        shops = (
            ShopProfile.objects.exclude(user__verification_status="rejected")
            .filter(
                Q(roles__id__in=all_matched_ids, roles__is_active=True)
                | Q(activity__roles__id__in=all_matched_ids, activity__roles__is_active=True)
                | Q(activity__roles_m2m__id__in=all_matched_ids, activity__roles_m2m__is_active=True)
                | Q(activity__category__roles__id__in=all_matched_ids, activity__category__roles__is_active=True)
            )
            .select_related("user", "activity", "activity__category")
            .distinct()
        )
        for shop in shops:
            if selected_city and getattr(shop.user, "city", "") != selected_city:
                continue
            if not is_employer_visible_for_seek(shop, limit=unverified_limit):
                continue
            roles_by_track = {"professional": [], "academic": []}
            for role in shop.get_activity_roles():
                for track in ("professional", "academic"):
                    if role.pk in matched_by_track[track]:
                        roles_by_track[track].append(role)
            for track, roles in roles_by_track.items():
                if roles:
                    shop_cards_by_track[track].append({"shop": shop, "roles": roles})

        institutions = (
            InstitutionProfile.objects.exclude(user__verification_status="rejected")
            .filter(
                Q(roles__id__in=all_matched_ids, roles__is_active=True)
                | Q(institution_type__roles__id__in=all_matched_ids, institution_type__roles__is_active=True)
                | Q(institution_type__roles_m2m__id__in=all_matched_ids, institution_type__roles_m2m__is_active=True)
            )
            .select_related("user", "institution_type")
            .distinct()
        )
        for institution in institutions:
            if selected_city and getattr(institution.user, "city", "") != selected_city:
                continue
            if not is_employer_visible_for_seek(institution, limit=unverified_limit):
                continue
            roles_by_track = {"professional": [], "academic": []}
            for role in institution.get_activity_roles():
                for track in ("professional", "academic"):
                    if role.pk in matched_by_track[track]:
                        roles_by_track[track].append(role)
            for track, roles in roles_by_track.items():
                if roles:
                    institution_cards_by_track[track].append({
                        "institution": institution,
                        "roles": roles,
                    })

    def _build_groups(cards, kind, track_key):
        """دمج البطاقات: بطاقة واحدة لكل فئة (نشاط تجاري أو نوع مؤسسة).

        مثال: مدرستان أو وظيفتان فرعيتان بنفس الجهة («حارس» و«سائق») => بطاقة «مدرسة» واحدة فقط تظهر ويتم اختيارها.
        """
        groups = {}
        for entry in cards:
            employer = entry.get("shop") or entry.get("institution")
            if kind == "shop":
                category = getattr(employer, "activity", None)
            else:
                category = getattr(employer, "institution_type", None)
            for role in entry["roles"]:
                if category is None:
                    category = getattr(role, "activity", None) or getattr(role, "institution_type", None)
                if category is None:
                    continue
                key = category.pk
                group = groups.get(key)
                if group is None:
                    group = {
                        "kind": kind,
                        "category_id": category.pk,
                        "label": category.name or ("محل تجاري" if kind == "shop" else "مؤسسة تعليمية"),
                        "icon": getattr(category, "icon", "") or ("🏪" if kind == "shop" else "🏫"),
                        "roles": [],
                        "role_ids": [],
                        "role_names": [],
                        "role_items": [],
                        "cities": [],
                        "employer_ids": set(),
                        "employers_count": 0,
                    }
                    groups[key] = group

                if role.pk not in group["role_ids"]:
                    r_track = role_track(role)
                    _, matched_by_prof, matched_by_spec = _role_direct_link_match(worker_profile, role)
                    is_by_profession = (r_track == "professional") or (matched_by_prof and not matched_by_spec)
                    m_term = worker_matched_term(worker_profile, role, track_key) or role.name
                    group["role_ids"].append(role.pk)
                    group["roles"].append(role)
                    group["role_names"].append(role.name)
                    group["role_items"].append({
                        "id": role.pk,
                        "name": role.name,
                        "matched_term": m_term,
                        "is_by_profession": is_by_profession,
                        "track": r_track,
                    })

                emp_id = getattr(employer, "pk", None)
                if emp_id:
                    group["employer_ids"].add(emp_id)

                city = (getattr(getattr(employer, "user", None), "city", "") or "").strip()
                if city and city not in group["cities"]:
                    group["cities"].append(city)

        result = list(groups.values())
        for group in result:
            group["employers_count"] = len(group.pop("employer_ids"))
            group["role_display"] = "، ".join(group["role_names"])
            group["pair_values_joined"] = ",".join(f"{group['category_id']}:{rid}" for rid in group["role_ids"])
            group["roles_json"] = json.dumps(group["role_items"], ensure_ascii=False)
            cities = group["cities"]
            if not cities:
                group["cities_display"] = ""
            elif len(cities) == 1:
                group["cities_display"] = cities[0]
            else:
                group["cities_display"] = "عدة مدن"
            group["city_match"] = 0 if (user_city and user_city in cities) else 1
        result.sort(key=lambda g: (g["city_match"], g["label"]))
        return result

    shop_groups_by_track = {
        key: _build_groups(shop_cards_by_track[key], "shop", key)
        for key in ("professional", "academic")
    }
    institution_groups_by_track = {
        key: _build_groups(institution_cards_by_track[key], "institution", key)
        for key in ("professional", "academic")
    }

    for tab in available_tracks:
        key = tab["key"]
        tab["count"] = (
            len(shop_groups_by_track[key]) + len(institution_groups_by_track[key])
        )

    shop_cards = shop_groups_by_track[selected_track]
    institution_cards = institution_groups_by_track[selected_track]

    other_track = None
    for tab in available_tracks:
        if tab["key"] != selected_track and tab["count"]:
            other_track = tab
            break

    settings = PlatformSettings.get_settings()
    badge = request.user.get_subscription_badge()
    max_selections = settings.max_shop_selections
    worker_terms = worker_terms_for_track(worker_profile, selected_track)

    if selected_track == "academic":
        track_label = "التخصص"
        notes_label = "💬 رسالة خاصة بطلبك حسب التخصص "
        notes_placeholder = "اكتب ملاحظاتك بخصوص تخصصك وخبرتك الأكاديمية..."
        section_label = "تخصصك"
    else:
        track_label = "المهنة"
        notes_label = "💬 رسالة خاصة بطلبك حسب المهنة "
        notes_placeholder = "اكتب ملاحظاتك بخصوص مهنتك وخبرتك العملية..."
        section_label = "مهنتك"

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
        "selected_track": selected_track,
        "track_label": track_label,
        "section_label": section_label,
        "notes_label": notes_label,
        "notes_placeholder": notes_placeholder,
        "available_tracks": available_tracks,
        "other_track": other_track,
        "cities": cities,
        "selected_city": selected_city,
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

    if request.user.requires_complete_profile_for_action("job_request"):
        messages.warning(
            request,
            "لقد وصلت إلى الحد المسموح لطلبات الوظائف قبل إكمال البيانات — يرجى إكمال بياناتك للمتابعة.",
        )
        return redirect("accounts:complete_profile")

    if not request.user.is_verified() and (request.user.is_rejected_verification() or request.user.profile_completed):
        messages.warning(request, "حسابك قيد التوثيق — يجب اعتماد حسابك أولاً.")
        return redirect("accounts:dashboard")

    city = (request.POST.get("city") or "").strip()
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
            for item in str(raw).split(","):
                item = item.strip()
                parts = item.split(":", 1)
                if len(parts) == 2 and parts[0].isdigit() and parts[1].isdigit():
                    pairs.append((int(parts[0]), int(parts[1])))
        return list(dict.fromkeys(pairs))

    shop_role_pairs = _parse_pairs("shop_role_pairs")
    institution_role_pairs = _parse_pairs("institution_role_pairs")
    # أزواج (فئة النشاط : وظيفة فرعية) — بطاقة واحدة لكل فئة ووظيفة
    activity_role_pairs = _parse_pairs("activity_role_pairs")
    # أزواج (نوع المؤسسة : وظيفة فرعية) — بطاقة واحدة لكل نوع ووظيفة
    institution_type_role_pairs = _parse_pairs("institution_type_role_pairs")

    from .services import role_track, worker_matched_term, worker_matches_role

    worker_profile = getattr(request.user, "worker_profile", None)
    submitted_track = (request.POST.get("track") or "").strip()
    if submitted_track not in (DirectJobSeekRequest.Track.PROFESSIONAL, DirectJobSeekRequest.Track.ACADEMIC):
        submitted_track = ""

    def _seek_redirect(track=""):
        if track:
            return redirect(f"{reverse('jobs:seek_step1')}?track={track}")
        return redirect("jobs:seek_step1")

    # فحص الرصيد / الاشتراك
    if not request.user.has_seek_request_quota():
        messages.warning(
            request,
            "لقد استنفدت رصيدك المجاني — يرجى الاشتراك في إحدى الباقات للاستمرار في التقديم على الوظائف."
        )
        return redirect("jobs:subscription_plans")

    # مدة بقاء طلب التوظيف المباشر حسب الباقة/الإعدادات العامة
    seek_days = request.user.get_direct_seek_validity_days()
    seek_expires_at = timezone.now() + timedelta(days=seek_days) if seek_days > 0 else None
    prev_max_seek_id = (
        request.user.direct_job_requests.order_by("-id").values_list("id", flat=True).first() or 0
    )

    # فحص الحد الأقصى للاختيارات
    settings = PlatformSettings.get_settings()
    max_selections = settings.max_shop_selections
    unique_employers = {("shop", sid) for sid, _ in shop_role_pairs}
    unique_employers.update(("inst", iid) for iid, _ in institution_role_pairs)
    unique_groups = {("act", aid) for aid, _ in activity_role_pairs}
    unique_groups.update(("itype", iid) for iid, _ in institution_type_role_pairs)
    total_selections = (
        len(selected_activity_ids)
        + len(selected_inst_type_ids)
        + len(unique_employers)
        + len(unique_groups)
    )

    if max_selections > 0 and total_selections > max_selections:
        messages.error(
            request,
            f"يمكنك اختيار {max_selections} جهات كحد أقصى — لقد اخترت {total_selections}."
        )
        return _seek_redirect(submitted_track)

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
        + len(activity_role_pairs)
        + len(institution_type_role_pairs)
    )
    if total_selections == 0:
        messages.error(request, "يرجى تحديد فئة ووظيفة  واحدة على الأقل.")
        return _seek_redirect(submitted_track)

    # تحديد المسار: إما مهنة أو تخصص — حتى لا يختلط أحدهما بالآخر
    track = submitted_track
    inferred_role = None
    for _, role_id in (
        shop_role_pairs
        + institution_role_pairs
        + activity_role_pairs
        + institution_type_role_pairs
    ):
        inferred_role = ActivityRole.objects.filter(pk=role_id).first()
        if inferred_role is not None:
            break
    if inferred_role is None and selected_activity_ids:
        inferred_role = ActivityRole.objects.filter(
            activity_id__in=selected_activity_ids, is_active=True
        ).first()
    if inferred_role is None and selected_inst_type_ids:
        inferred_role = ActivityRole.objects.filter(
            institution_type_id__in=selected_inst_type_ids, is_active=True
        ).first()
    if not track:
        if inferred_role is not None:
            track = role_track(inferred_role)
        else:
            track = "academic" if (worker_profile and worker_profile.is_academic()) else "professional"

    track_label = "التخصص" if track == "academic" else "المهنة"

    use_custom_per_skill = request.POST.get("custom_per_skill") == "1"

    def _role_fields(role_obj):
        if not use_custom_per_skill:
            return qualification, notes
        r_qual = request.POST.get(f"qualification_role_{role_obj.pk}", "").strip() or qualification
        r_notes = request.POST.get(f"notes_role_{role_obj.pk}", "").strip() or notes
        return r_qual, r_notes

    from .services import is_employer_visible_for_seek

    unverified_limit = int(getattr(settings, "unverified_employer_max_requests", 0) or 0)
    created_count = 0
    _now = timezone.now()

    def _has_active_seek(activity_obj, role_obj):
        return (
            DirectJobSeekRequest.objects.filter(
                user=request.user,
                activity=activity_obj,
                activity_role=role_obj,
                status__in=[
                    DirectJobSeekRequest.Status.PENDING,
                    DirectJobSeekRequest.Status.CONTACTED,
                ],
            )
            .filter(Q(expires_at__isnull=True) | Q(expires_at__gte=_now))
            .exists()
        )

    # المحلات المحددة: طلب مباشر لصاحب المحل بوظيفة مرتبطة به ومطابقة لملف المستخدم فقط
    for shop_id, role_id in shop_role_pairs:
        try:
            shop = ShopProfile.objects.select_related("activity", "user").exclude(
                user__verification_status="rejected"
            ).get(pk=shop_id)
        except ShopProfile.DoesNotExist:
            continue
        if not is_employer_visible_for_seek(shop, limit=unverified_limit):
            continue
        role = shop.get_activity_roles().filter(pk=role_id).first()
        if role is None or not worker_matches_role(worker_profile, role, track):
            continue
        if _has_active_seek(shop.activity, role):
            continue
        matched_term = worker_matched_term(worker_profile, role, track) or role.name
        role_qual, role_notes = _role_fields(role)
        try:
            DirectJobSeekRequest.objects.create(
                user=request.user,
                activity=shop.activity,
                activity_role=role,
                target_shop=shop,
                seek_track=track,
                matched_term=matched_term,
                city=city,
                qualification_or_skills=role_qual,
                notes=role_notes,
                is_free_quota_used=not request.user.is_subscribed,
                expires_at=seek_expires_at,
            )
            created_count += 1
        except Exception:
            logger.exception("تعذر إنشاء طلب وظيفة للمحل %s", shop_id)

    # المؤسسات التعليمية المحددة: طلب مباشر للمؤسسة بوظيفة فرعية مطابقة فقط
    for inst_id, role_id in institution_role_pairs:
        try:
            institution = InstitutionProfile.objects.select_related("institution_type", "user").exclude(
                user__verification_status="rejected"
            ).get(pk=inst_id)
        except InstitutionProfile.DoesNotExist:
            continue
        if not is_employer_visible_for_seek(institution, limit=unverified_limit):
            continue
        role = institution.get_activity_roles().filter(pk=role_id).first()
        if role is None or not worker_matches_role(worker_profile, role, track):
            continue
        if _has_active_seek(None, role):
            continue
        matched_term = worker_matched_term(worker_profile, role, track) or role.name
        role_qual, role_notes = _role_fields(role)
        try:
            DirectJobSeekRequest.objects.create(
                user=request.user,
                target_institution=institution,
                target_institution_type=institution.institution_type,
                activity_role=role,
                seek_track=track,
                matched_term=matched_term,
                city=city,
                qualification_or_skills=role_qual,
                notes=role_notes,
                is_free_quota_used=not request.user.is_subscribed,
                expires_at=seek_expires_at,
            )
            created_count += 1
        except Exception:
            logger.exception("تعذر إنشاء طلب وظيفة للمؤسسة %s", inst_id)

    # فئات الأنشطة التجارية: طلب واحد لكل (نشاط + وظيفة فرعية) يصل لكل محلات النشاط
    for act_id, role_id in activity_role_pairs:
        try:
            activity = ShopActivity.objects.get(pk=act_id, is_active=True)
        except ShopActivity.DoesNotExist:
            continue
        role = activity.all_active_roles().filter(pk=role_id).first() or ActivityRole.objects.filter(
            pk=role_id, is_active=True
        ).first()
        if role is None or not worker_matches_role(worker_profile, role, track):
            continue
        if _has_active_seek(activity, role):
            continue
        matched_term = worker_matched_term(worker_profile, role, track) or role.name
        role_qual, role_notes = _role_fields(role)
        try:
            DirectJobSeekRequest.objects.create(
                user=request.user,
                activity=activity,
                activity_role=role,
                seek_track=track,
                matched_term=matched_term,
                city=city,
                qualification_or_skills=role_qual,
                notes=role_notes,
                is_free_quota_used=not request.user.is_subscribed,
                expires_at=seek_expires_at,
            )
            created_count += 1
        except Exception:
            logger.exception("تعذر إنشاء طلب وظيفة  لفئة النشاط %s", act_id)

    # أنواع المؤسسات التعليمية: طلب واحد لكل (نوع مؤسسة + وظيفة فرعية)
    for it_id, role_id in institution_type_role_pairs:
        try:
            inst_type = InstitutionType.objects.get(pk=it_id, is_active=True)
        except InstitutionType.DoesNotExist:
            continue
        role = inst_type.all_active_roles().filter(pk=role_id).first() or ActivityRole.objects.filter(
            pk=role_id, is_active=True, institutions__institution_type=inst_type
        ).first()
        if role is None or not worker_matches_role(worker_profile, role, track):
            continue
        if _has_active_seek(None, role):
            continue
        matched_term = worker_matched_term(worker_profile, role, track) or role.name
        role_qual, role_notes = _role_fields(role)
        try:
            DirectJobSeekRequest.objects.create(
                user=request.user,
                target_institution_type=inst_type,
                activity_role=role,
                seek_track=track,
                matched_term=matched_term,
                city=city,
                qualification_or_skills=role_qual,
                notes=role_notes,
                is_free_quota_used=not request.user.is_subscribed,
                expires_at=seek_expires_at,
            )
            created_count += 1
        except Exception:
            logger.exception("تعذر إنشاء طلب وظيفة لنوع المؤسسة %s", it_id)

    for act_id in selected_activity_ids:
        try:
            activity = ShopActivity.objects.get(pk=act_id, is_active=True)
            role_id = request.POST.get(f"role_id_{act_id}")
            activity_role = activity.all_active_roles().filter(pk=role_id).first() if role_id else None
            if (
                activity_role is None
                or role_track(activity_role) != track
                or not worker_matches_role(worker_profile, activity_role, track)
            ):
                activity_role = next(
                    (
                        role for role in activity.all_active_roles()
                        if role_track(role) == track and worker_matches_role(worker_profile, role, track)
                    ),
                    None,
                )
            if activity_role is None:
                continue
            if _has_active_seek(activity, activity_role):
                continue
            matched_term = worker_matched_term(worker_profile, activity_role, track) or activity_role.name
            role_qual, role_notes = _role_fields(activity_role)

            DirectJobSeekRequest.objects.create(
                user=request.user,
                activity=activity,
                activity_role=activity_role,
                seek_track=track,
                matched_term=matched_term,
                city=city,
                qualification_or_skills=role_qual,
                notes=role_notes,
                is_free_quota_used=not request.user.is_subscribed,
                expires_at=seek_expires_at,
            )
            created_count += 1
        except Exception:
            logger.exception("تعذر إنشاء طلب وظيفة للنشاط %s", act_id)
            continue

    for it_id in selected_inst_type_ids:
        try:
            from accounts.models import InstitutionType
            inst_type = InstitutionType.objects.get(pk=it_id, is_active=True)
            role_id = request.POST.get(f"role_id_inst_{it_id}")
            activity_role = inst_type.all_active_roles().filter(pk=role_id).first() if role_id else None
            if (
                activity_role is None
                or role_track(activity_role) != track
                or not worker_matches_role(worker_profile, activity_role, track)
            ):
                activity_role = next(
                    (
                        role for role in inst_type.all_active_roles()
                        if role_track(role) == track and worker_matches_role(worker_profile, role, track)
                    ),
                    None,
                )
            if activity_role is None:
                continue
            if _has_active_seek(None, activity_role):
                continue
            matched_term = worker_matched_term(worker_profile, activity_role, track) or activity_role.name
            role_qual, role_notes = _role_fields(activity_role)

            DirectJobSeekRequest.objects.create(
                user=request.user,
                target_institution_type=inst_type,
                activity_role=activity_role,
                seek_track=track,
                matched_term=matched_term,
                city=city,
                qualification_or_skills=role_qual,
                notes=role_notes,
                is_free_quota_used=not request.user.is_subscribed,
                expires_at=seek_expires_at,
            )
            created_count += 1
        except Exception:
            logger.exception("تعذر إنشاء طلب وظيفة  لنوع المؤسسة %s", it_id)
            continue

    # خصم من رصيد طلبات التوظيف مرة واحدة للعملية كاملة
    if created_count == 0:
        messages.error(request, "لم يتم إنشاء أي طلب — تأكد من اختيار وظيفة تناسب ملفك الشخصي في المسار المحدد.")
        return _seek_redirect(track)
    request.user.use_seek_request_quota()

    # إشعار أصحاب الأعمال والأنشطة والوظائف الفرعية لكل صف تم إنشاؤه من طلب الباحث الجديد
    try:
        from accounts.services.notifications import notify_matching_employers_for_seek_requests_async
        new_seek_ids = list(
            request.user.direct_job_requests.filter(id__gt=prev_max_seek_id)
            .order_by("id")
            .values_list("id", flat=True)
        )
        if new_seek_ids:
            notify_matching_employers_for_seek_requests_async(new_seek_ids)
    except Exception:
        logger.exception("فشل إرسال إشعارات طلب البحث للمستخدم %s", request.user.pk)

    messages.success(
        request,
        f"تم نشر طلبك حسب {track_label} بنجاح لـ {created_count} جهة."
        " أصبح طلبك متاحاً للجهات المعتمدة المطابقة في مدينتك دون كشف أسمائها."
    )
    return redirect("jobs:my_seek_requests")


@login_required
@role_required("worker")
def my_seek_requests(request):
    """عرض طلبات العامل المتاحة مجمعة ومختصرة حسب التخصص أو المهنة دون بطاقات منفصلة لكل طلب."""
    from .services import purge_expired_seek_requests

    purge_expired_seek_requests()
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

    user_city = (request.user.city or "").strip()

    # حساب الجهات المطابقة لكل طلب
    for r in reqs:
        target_city = (r.city or user_city or "").strip()
        r.display_city = target_city
        if r.target_shop_id:
            r.matching_shops = [r.target_shop]
        elif r.activity_id:
            shop_qs = ShopProfile.objects.filter(
                activity=r.activity,
                user__posted_jobs__isnull=False,
            ).exclude(user__verification_status="rejected").select_related("user")
            if r.activity_role_id:
                role_shops = shop_qs.filter(roles__id=r.activity_role_id)
                if role_shops.exists():
                    shop_qs = role_shops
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
                user__posted_jobs__isnull=False,
            ).exclude(user__verification_status="rejected").select_related("user")
            if r.activity_role_id:
                role_insts = inst_qs.filter(roles__id=r.activity_role_id)
                if role_insts.exists():
                    inst_qs = role_insts
            if target_city:
                city_insts = inst_qs.filter(user__city=target_city)
                r.matching_institutions = list(city_insts) if city_insts.exists() else list(inst_qs)
            else:
                r.matching_institutions = list(inst_qs)
        else:
            r.matching_institutions = []

        r.recipient_count = len(r.matching_shops) + len(r.matching_institutions)

    # تجميع الطلبات حسب المهنة أو التخصص:
    # بطاقة واحدة موجزة لكل مهنة/تخصص بدلاً من بطاقة منفصلة لكل طلب
    grouped = {}
    grouped_order = []

    for r in reqs:
        track = r.seek_track or DirectJobSeekRequest.Track.PROFESSIONAL
        track_label = "تخصص" if track == DirectJobSeekRequest.Track.ACADEMIC else "مهنة"
        track_icon = "🎓" if track == DirectJobSeekRequest.Track.ACADEMIC else "💼"
        term = (r.matched_term_display or "").strip() or ("تخصص عام" if track == DirectJobSeekRequest.Track.ACADEMIC else "مهنة عامة")

        key = (track, term)
        if key not in grouped:
            grouped[key] = {
                "track": track,
                "track_label": track_label,
                "track_icon": track_icon,
                "term": term,
                "requests": [],
                "shop_ids": set(),
                "institution_ids": set(),
                "status": "pending",
                "status_display": "⏳ قيد المعالجة والعرض",
                "created_at": r.created_at,
                "expires_at": r.expires_at,
                "days_remaining": r.days_remaining,
                "contacts": [],
                "cities": set(),
                "role_names": set(),
            }
            grouped_order.append(key)

        g = grouped[key]
        g["requests"].append(r)

        if r.activity_role:
            g["role_names"].add(r.activity_role.name)

        if r.city:
            g["cities"].add(r.city)

        if r.created_at and (not g["created_at"] or r.created_at > g["created_at"]):
            g["created_at"] = r.created_at
        if r.expires_at and (not g["expires_at"] or r.expires_at > g["expires_at"]):
            g["expires_at"] = r.expires_at
            g["days_remaining"] = r.days_remaining

        # دمج المحلات والمؤسسات الفريدة التي وصلها الطلب
        for s in r.matching_shops:
            g["shop_ids"].add(s.pk)
        for i in r.matching_institutions:
            g["institution_ids"].add(i.pk)

        # تحديد الحالة الإجمالية للبطاقة
        if r.status == DirectJobSeekRequest.Status.HIRED:
            g["status"] = "hired"
            g["status_display"] = " تم القبول "
        elif r.status == DirectJobSeekRequest.Status.CONTACTED and g["status"] != "hired":
            g["status"] = "contacted"
            g["status_display"] = "📞 تم التواصل"
        elif r.status == DirectJobSeekRequest.Status.EXPIRED and g["status"] not in ("hired", "contacted"):
            g["status"] = "expired"
            g["status_display"] = "منتهي"

        # جهات التواصل إذا تم التواصل أو التوظيف
        if r.status in (DirectJobSeekRequest.Status.CONTACTED, DirectJobSeekRequest.Status.HIRED):
            if r.target_shop and r.target_shop.pk not in [c.get("pk") for c in g["contacts"]]:
                g["contacts"].append({
                    "pk": r.target_shop.pk,
                    "kind": "shop",
                    "icon": "🏪",
                    "name": r.target_shop.shop_name,
                    "city": r.target_shop.user.city or "",
                    "is_hired": (r.status == DirectJobSeekRequest.Status.HIRED),
                })
            elif r.target_institution and r.target_institution.pk not in [c.get("pk") for c in g["contacts"]]:
                g["contacts"].append({
                    "pk": r.target_institution.pk,
                    "kind": "institution",
                    "icon": "🏫",
                    "name": r.target_institution.institution_name,
                    "city": r.target_institution.user.city or "",
                    "is_hired": (r.status == DirectJobSeekRequest.Status.HIRED),
                })

    seek_cards = []
    for key in grouped_order:
        g = grouped[key]
        g["shops_count"] = len(g["shop_ids"])
        g["institutions_count"] = len(g["institution_ids"])
        g["total_recipients"] = g["shops_count"] + g["institutions_count"]
        g["requests_count"] = len(g["requests"])
        g["cities_display"] = "، ".join(sorted(g["cities"]))
        g["roles_display"] = "، ".join(sorted(g["role_names"]))
        seek_cards.append(g)

    badge = request.user.get_subscription_badge()
    subscription_info = request.user.get_subscription_details()

    active_tab = request.GET.get("tab", "seek").strip()
    if active_tab not in ("seek", "apps"):
        active_tab = "seek"

    return render(
        request, "jobs/my_seek_requests.html", {
            "reqs": reqs,
            "apps": apps,
            "seek_cards": seek_cards,
            "active_tab": active_tab,
            "badge": badge,
            "subscription_info": subscription_info,
        }
    )


@login_required
@role_required(["shop_owner", "institution"])
def seek_inbox(request):
    """صندوق وارد صاحب العمل: طلبات الباحثين التي تستهدف نشاطه — يقبل أو يرفض بعد مراجعة البروفايل."""
    from .services import purge_expired_seek_requests

    purge_expired_seek_requests()
    sp = getattr(request.user, "shop_profile", None)
    ip = getattr(request.user, "institution_profile", None)
    inbox = get_seek_inbox_for_employer(request.user)
    subscription_info = request.user.get_subscription_details()
    full_access = request.user.has_full_directory_access()
    if not request.user.is_verified():
        from .services import is_employer_visible_for_seek
        emp_profile = sp or ip
        if emp_profile is not None and not is_employer_visible_for_seek(emp_profile):
            full_access = False
            subscription_info["verification_blocked"] = True
    from collections import Counter
    from django.core.paginator import Paginator

    role_counts = Counter(it["request"].activity_role_id for it in inbox)
    total = len(inbox)
    page_obj = Paginator(inbox, 20).get_page(request.GET.get("page"))
    for it in page_obj:
        it["role_total"] = role_counts.get(it["request"].activity_role_id, 0)
    return render(
        request,
        "jobs/seek_inbox.html",
        {
            "inbox": page_obj,
            "page_obj": page_obj,
            "total": total,
            "full_access": full_access,
            "subscription_info": subscription_info,
        },
    )


@login_required
@role_required(["shop_owner", "institution"])
@require_POST
def seek_decision(request, pk, decision):
    """قرار صاحب العمل على طلب باحث: تواصل / توظيف / إغلاق (رفض)."""
    from django.shortcuts import get_object_or_404

    if decision not in ("contact", "hire", "close"):
        messages.error(request, "قرار غير معروف.")
        return redirect("jobs:seek_inbox")

    req = get_object_or_404(DirectJobSeekRequest.objects.select_related("user", "user__worker_profile", "activity", "activity_role"), pk=pk)
    # تحقق أن الطلب يخص هذا صاحب العمل فعلاً (يظهر في صندوقه)
    inbox_ids = {item["request"].pk for item in get_seek_inbox_for_employer(request.user)}
    if req.pk not in inbox_ids:
        messages.error(request, "هذا الطلب غير موجه لنشاطك.")
        return redirect("jobs:seek_inbox")

    if decision in ("contact", "hire"):
        if request.user.is_action_blocked_by_verification():
            messages.warning(
                request,
                "حسابك قيد المراجعة والتوثيق — يمكنك الاطلاع على الطلبات، لكن التواصل والتوظيف متاحان بعد اعتماد التوثيق.",
            )
            return redirect("jobs:seek_inbox")
        if not request.user.has_full_directory_access():
            if request.user.is_blocked_by_verification_limit("profile_open"):
                messages.warning(
                    request,
                    "تم إيقاف التواصل حتى إكمال بياناتك وتوثيق حسابك.",
                )
                return redirect("accounts:complete_profile")
            messages.warning(
                request,
                "بيانات الباحثين والتواصل معهم متاحة للمشتركين فقط — يرجى تفعيل إحدى باقات الاشتراك.",
            )
            return redirect("jobs:subscription_plans")
        if not request.user.unlock_worker(req.user):
            messages.warning(
                request,
                "لقد استنفدت رصيد فتح الملفات المتاح لك — يرجى ترقية باقتك للتواصل مع الكوادر.",
            )
            return redirect("jobs:subscription_plans")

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
        messages.info(request, "تم إغلاق الطلب .")
    else:
        messages.error(request, "قرار غير معروف.")
        return redirect("jobs:seek_inbox")

    req.save(update_fields=fields_to_update)

    # إشعار العامل بتفاعل صاحب العمل (تواصل أو توظيف)
    if decision in ("contact", "hire"):
        try:
            from accounts.services.notifications import notify_worker_seek_decision
            notify_worker_seek_decision(req, decision, request.user)
        except Exception:
            pass

    return redirect("jobs:seek_inbox")


def subscription_plans(request):
    """عرض باقات الاشتراك المتاحة — مفصولة تماماً بين الكوادر وأصحاب العمل مع تفاصيل الحساب."""
    settings = PlatformSettings.get_settings()
    plans = SubscriptionPlan.objects.filter(is_active=True)

    worker_plans = list(plans.filter(
        target_role__in=["all", "worker", "professional", "academic"]
    ).order_by("order", "price"))

    employer_plans = list(plans.filter(
        target_role__in=["all", "employer", "shop_owner", "institution"]
    ).order_by("order", "price"))

    subscription_info = None
    user_category = None
    active_sub = None
    current_plan_id = None

    if request.user.is_authenticated:
        if (
            not (request.user.is_staff or request.user.is_superuser)
            and not getattr(request.user, "free_plan_granted", False)
            and not getattr(request.user, "registered_in_free_mode", False)
            and not request.user.subscriptions.exists()
        ):
            request.user.apply_default_plan()
        request.user.refresh_subscription_status()
        subscription_info = request.user.get_subscription_details()
        active_sub = subscription_info.get("sub") or request.user.get_active_subscription()

        # تصفية الباقات لفئة المستخدم الدقيقة (مهني/أكاديمي/محل/مؤسسة) قبل تحديد الباقة الحالية
        if not (request.user.is_staff or request.user.is_superuser):
            worker_plans = [p for p in worker_plans if p.matches_user(request.user)]
            employer_plans = [p for p in employer_plans if p.matches_user(request.user)]

        role_plans = worker_plans if request.user.is_worker() else employer_plans
        if active_sub and active_sub.plan_id:
            current_plan_id = active_sub.plan_id
        elif subscription_info.get("is_trial") and subscription_info.get("is_active"):
            worker_type = getattr(getattr(request.user, "worker_profile", None), "worker_type", None)
            default_p = settings.resolve_default_plan(request.user.role, worker_type)
            if default_p and default_p.is_active and default_p.matches_user(request.user, worker_type):
                current_plan_id = default_p.id
            else:
                free_p = next((p for p in role_plans if p.is_free or p.price == 0), None)
                if free_p:
                    current_plan_id = free_p.id

        # الباقة المجانية الهدية تظهر مرة واحدة فقط عند إنشاء الحساب الجديد
        # (أو خلال فترة سريانها كباقة حالية)، ثم تختفي نهائياً بعد انتهائها.
        # ولا تظهر في الوضع المجاني الشامل لأن النظام يعمل بنظام الباقات.
        is_global_free = bool(subscription_info.get("is_free_mode"))
        trial_already_expired = bool(
            request.user.free_trial_expires_at and request.user.free_trial_expires_at < timezone.now()
        )
        if request.user.is_staff or request.user.is_superuser:
            show_gift_plans = not is_global_free
        else:
            show_gift_plans = (
                (not is_global_free)
                and (not request.user.subscriptions.exists())
                and (not trial_already_expired)
            )

        def _decorate_and_filter(plan_list):
            decorated = []
            for p in plan_list:
                is_current = bool(subscription_info.get("is_active") and p.id == current_plan_id)
                p.is_current_active = is_current
                p.active_sub = active_sub if is_current else None
                is_free_plan = bool(p.is_free or p.price == 0)
                p.is_gift = is_free_plan
                if is_free_plan:
                    p.gift_badge = "هدية مجانية عند إنشاء الحساب"
                    # لا تظهر الباقة المجانية للمستخدم مطلقاً إلا إذا كان مشتركاً بها حالياً
                    if is_current:
                        decorated.append(p)
                else:
                    decorated.append(p)
            return decorated

        worker_plans = _decorate_and_filter(worker_plans)
        employer_plans = _decorate_and_filter(employer_plans)

        if request.user.is_worker():
            user_category = "worker"
        else:
            user_category = "employer"
        tab_param = request.GET.get("tab")
        active_tab = tab_param if tab_param in ("worker", "employer") else user_category
    else:
        # للزوار غير المسجلين: إظهار الباقات وتوضيح باقة الهدية عند إنشاء الحساب (وتُخفى الباقة المجانية في الوضع المجاني)
        if settings.is_free_mode_active:
            worker_plans = [p for p in worker_plans if not (p.is_free or p.price == 0)]
            employer_plans = [p for p in employer_plans if not (p.is_free or p.price == 0)]
        else:
            for p in worker_plans:
                if p.is_free or p.price == 0:
                    p.is_gift = True
                    p.gift_badge = "هدية مجانية عند إنشاء الحساب"
            for p in employer_plans:
                if p.is_free or p.price == 0:
                    p.is_gift = True
                    p.gift_badge = "هدية مجانية عند إنشاء الحساب"

        tab_param = request.GET.get("tab")
        active_tab = tab_param if tab_param in ("worker", "employer") else "worker"

    referral_active_count = 0
    if request.user.is_authenticated:
        phone_digits = re.sub(r"\D", "", str(request.user.phone or ""))
        username_digits = re.sub(r"\D", "", str(request.user.username or ""))
        ref_q = Q()
        for d in {phone_digits, username_digits}:
            if not d:
                continue
            ref_q |= Q(referrer_phone=d)
            if len(d) >= 9:
                ref_q |= Q(referrer_phone__endswith=d[-9:])
        if ref_q:
            referral_active_count = ReferralRecord.objects.filter(
                ref_q, is_counter_reset=False
            ).count()

    wallets = list(PaymentWallet.objects.filter(is_active=True))
    wallets_dict = {
        str(w.id): {
            "name": w.name or "",
            "icon": w.icon or "💳",
            "number": w.account_number or "",
            "accountName": w.account_name or "",
            "note": (w.payment_note or "").replace("\r\n", "<br>").replace("\n", "<br>"),
        }
        for w in wallets
    }

    return render(
        request, "jobs/subscription_plans.html", {
            "settings": settings,
            "worker_plans": worker_plans,
            "employer_plans": employer_plans,
            "subscription_info": subscription_info,
            "user_category": user_category,
            "active_tab": active_tab,
            "active_sub": active_sub,
            "wallets": wallets,
            "wallets_dict": wallets_dict,
            "referral_active_count": referral_active_count,
        }
    )


@login_required
def api_get_roles(request, activity_id):
    """API: جلب الوظائف الفرعية لنشاط معين (FK + M2M + الاسم المخصص) (AJAX)."""
    from accounts.models import ActivityRole, ShopActivity

    activity = ShopActivity.objects.filter(pk=activity_id).first()
    if activity is None:
        return JsonResponse([], safe=False)
    roles = list(activity.all_active_roles())
    ActivityRole.attach_display_names(roles, activity=activity)
    data = [
        {
            "id": r.pk,
            "name": r.display_name,
            "default_name": r.name,
            "icon": r.icon,
            "is_academic": r.is_academic,
            "description": r.description,
        }
        for r in roles
    ]
    return JsonResponse(data, safe=False)


@login_required
def api_get_shops_for_activity(request, activity_id):
    """API: جلب المحلات المتاحة لنشاط معين (AJAX)."""
    from .services import is_employer_visible_for_seek

    unverified_limit = int(
        getattr(PlatformSettings.get_settings(), "unverified_employer_max_requests", 0) or 0
    )
    shops = (
        ShopProfile.objects.filter(activity_id=activity_id)
        .exclude(user__verification_status="rejected")
        .select_related("user")
    )
    has_dir_access = request.user.has_full_directory_access()
    data = []
    for s in shops:
        if not is_employer_visible_for_seek(s, limit=unverified_limit):
            continue
        item = {
            "id": s.id,
            "name": s.shop_name,
            "city": s.user.city or "",
            "type": "shop",
        }
        if has_dir_access:
            item["address"] = s.address or ""
        data.append(item)
    return JsonResponse(data, safe=False)


def _role_employer_counts(role):
    """حساب عدد المحلات والمؤسسات المتاحة للباحثين والمرتبطة بالوظيفة الفرعية."""
    from django.db.models import Q
    from .services import is_employer_visible_for_seek

    shop_q = Q(roles=role)
    act_ids = set()
    if role.activity_id:
        act_ids.add(role.activity_id)
    act_ids.update(role.activities.values_list("pk", flat=True))
    if act_ids:
        shop_q |= Q(activity_id__in=act_ids)
    cat_ids = list(role.activity_categories.values_list("pk", flat=True))
    if cat_ids:
        shop_q |= Q(activity__category_id__in=cat_ids)

    inst_q = Q(roles=role)
    type_ids = set()
    if role.institution_type_id:
        type_ids.add(role.institution_type_id)
    type_ids.update(role.institution_types.values_list("pk", flat=True))
    if type_ids:
        inst_q |= Q(institution_type_id__in=type_ids)

    unverified_limit = int(
        getattr(PlatformSettings.get_settings(), "unverified_employer_max_requests", 0) or 0
    )
    shops_qs = (
        ShopProfile.objects.exclude(user__verification_status="rejected")
        .filter(shop_q)
        .select_related("user")
        .distinct()
    )
    insts_qs = (
        InstitutionProfile.objects.exclude(user__verification_status="rejected")
        .filter(inst_q)
        .select_related("user")
        .distinct()
    )
    if unverified_limit <= 0:
        return shops_qs.count(), insts_qs.count()

    shops_count = sum(1 for s in shops_qs if is_employer_visible_for_seek(s, limit=unverified_limit))
    institutions_count = sum(1 for i in insts_qs if is_employer_visible_for_seek(i, limit=unverified_limit))
    return shops_count, institutions_count


@login_required
def browse_activity_category(request, category_id):
    """تصفح الوظائف الفرعية لفئة نشاط تجاري معين."""
    from django.db.models import Q
    from accounts.models import ShopActivityCategory, ActivityRole

    category = get_object_or_404(ShopActivityCategory, pk=category_id, is_active=True)
    activities = category.activities.filter(is_active=True).prefetch_related("roles", "roles_m2m")

    # جمع كل الوظائف الفرعية للفئة نفسها أو لأنشطتها أو لمحلات أنشطتها
    activity_ids = list(activities.values_list("pk", flat=True))
    role_q = Q(activity_categories=category)
    if activity_ids:
        role_q |= Q(activity_id__in=activity_ids) | Q(activities__id__in=activity_ids) | Q(shops__activity_id__in=activity_ids)

    roles = (
        ActivityRole.objects.filter(role_q, is_active=True)
        .distinct()
        .select_related("activity")
        .prefetch_related("shops", "institutions", "activities", "activity_categories", "institution_types")
        .order_by("name")
    )

    roles_data = []
    for role in roles:
        shops_count, institutions_count = _role_employer_counts(role)
        roles_data.append({
            "role": role,
            "shops_count": shops_count,
            "institutions_count": institutions_count,
            "total_employers": shops_count + institutions_count,
        })

    return render(request, "jobs/browse_activity_category.html", {
        "category": category,
        "activities": activities,
        "roles_data": roles_data,
    })


@login_required
def browse_institution_type(request, type_id):
    """تصفح الوظائف الفرعية لنوع مؤسسة تعليمية معين."""
    from django.db.models import Q
    from accounts.models import InstitutionType, ActivityRole

    inst_type = get_object_or_404(InstitutionType, pk=type_id, is_active=True)

    roles = (
        ActivityRole.objects.filter(
            Q(institution_type=inst_type)
            | Q(institution_types=inst_type)
            | Q(institutions__institution_type=inst_type),
            is_active=True,
        )
        .distinct()
        .select_related("institution_type")
        .prefetch_related("shops", "institutions", "activities", "activity_categories", "institution_types")
        .order_by("name")
    )

    roles_data = []
    for role in roles:
        shops_count, institutions_count = _role_employer_counts(role)
        roles_data.append({
            "role": role,
            "shops_count": shops_count,
            "institutions_count": institutions_count,
            "total_employers": shops_count + institutions_count,
        })

    return render(request, "jobs/browse_institution_type.html", {
        "inst_type": inst_type,
        "roles_data": roles_data,
    })


@login_required
def list_activity_categories(request):
    """قائمة فئات الأنشطة التجارية مع عدد الوظائف الفرعية لكل فئة."""
    from django.db.models import Q
    from accounts.models import ShopActivityCategory

    categories = ShopActivityCategory.objects.filter(is_active=True).prefetch_related("activities")

    categories_data = []
    for cat in categories:
        activity_ids = list(cat.activities.filter(is_active=True).values_list("pk", flat=True))
        role_q = Q(activity_categories=cat)
        if activity_ids:
            role_q |= (
                Q(activity_id__in=activity_ids)
                | Q(activities__id__in=activity_ids)
                | Q(shops__activity_id__in=activity_ids)
            )
        roles_count = ActivityRole.objects.filter(role_q, is_active=True).distinct().count()
        categories_data.append({
            "category": cat,
            "roles_count": roles_count,
        })

    return render(request, "jobs/list_activity_categories.html", {
        "categories_data": categories_data,
    })


@login_required
def list_institution_types(request):
    """قائمة أنواع المؤسسات التعليمية مع عدد الوظائف الفرعية لكل نوع."""
    from django.db.models import Q
    from accounts.models import InstitutionType, ActivityRole

    types = InstitutionType.objects.filter(is_active=True)

    types_data = []
    for t in types:
        roles_count = ActivityRole.objects.filter(
            Q(institution_type=t) | Q(institution_types=t) | Q(institutions__institution_type=t),
            is_active=True,
        ).distinct().count()
        types_data.append({
            "inst_type": t,
            "roles_count": roles_count,
        })

    return render(request, "jobs/list_institution_types.html", {
        "types_data": types_data,
    })


@login_required
@role_required(["shop_owner", "institution"])
def seek_inbox_grouped(request):
    from .services import purge_expired_seek_requests

    purge_expired_seek_requests()
    inbox = get_seek_inbox_for_employer(request.user)
    groups = {}
    for item in inbox:
        r = item["request"]
        role_name = r.activity_role.name if r.activity_role else (r.activity.name if r.activity else "عام")
        key = f"{r.track_label}: {role_name}"
        groups.setdefault(key, []).append(item)
    grouped = [{"role": k, "count": len(v), "items": v} for k, v in groups.items()]
    info = request.user.get_subscription_details()
    subscribed = bool(info.get("is_active") and info.get("has_quota"))
    return render(request, "jobs/seek_inbox_grouped.html", {
        "grouped": grouped, "total": len(inbox), "subscribed": subscribed, "info": info,
    })
