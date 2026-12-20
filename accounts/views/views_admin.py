from ..models import Rating as _Rating, Skill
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
from django.db.models import Count, Q
from django.shortcuts import get_object_or_404, redirect, render
from django.http import JsonResponse
from django.urls import reverse
from django.utils import timezone
from django.views.decorators.cache import never_cache
from django.views.decorators.csrf import ensure_csrf_cookie

from jobs.models import Application, Job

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
    RatingForm,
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

@login_required
def subscription_counters(request):
    """واجهة JSON لعدادات الباقة الحية — تُستخدم للتحديث اللحظي بدون إعادة تحميل."""
    from django.http import JsonResponse

    request.user.refresh_subscription_status()
    info = request.user.get_subscription_details()
    expires_at = info.get("expires_at")
    return JsonResponse({
        "ok": True,
        "state": info.get("state"),
        "account_type": info.get("account_type"),
        "plan_name": info.get("plan_name"),
        "remaining_days": info.get("remaining_days"),
        "expires_at_display": timezone.localtime(expires_at).strftime("%Y/%m/%d") if expires_at else "",
        "is_active": info.get("is_active"),
        "counters": request.user.get_live_counters(info=info),
    })


@staff_member_required
def admin_dashboard(request):
    import uuid
    from ..models import Profession, Specialization, InstitutionType, ShopActivity, ActivityRole, User, WorkerProfile, ShopProfile, InstitutionProfile, PaymentWallet
    from jobs.models import Job, Application, DirectJobSeekRequest

    if request.method == "POST":
        action = request.POST.get("action")
        if action == "add_wallet":
            w_name = (request.POST.get("name") or "").strip()
            w_icon = (request.POST.get("icon") or "💳").strip()
            w_number = (request.POST.get("account_number") or "").strip()
            w_account_name = (request.POST.get("account_name") or "").strip()
            w_note = (request.POST.get("payment_note") or "").strip()

            if not w_name:
                messages.error(request, "يرجى كتابة اسم المحفظة.")
            elif not w_number:
                messages.error(request, "يرجى إدخال رقم الحساب / المحفظة.")
            elif PaymentWallet.objects.filter(name__iexact=w_name, account_number=w_number).exists():
                messages.error(request, f"المحفظة «{w_name}» بنفس الرقم موجودة مسبقاً!")
            else:
                PaymentWallet.objects.create(
                    name=w_name,
                    icon=w_icon,
                    account_number=w_number,
                    account_name=w_account_name,
                    payment_note=w_note,
                    is_active=True,
                )
                cache.delete("admin_dashboard_metrics")
                messages.success(request, f"تمت إضافة محفظة الدفع «{w_name}» بنجاح!")
            return redirect("admin_dashboard")

        elif action == "delete_wallet":
            wallet_id = request.POST.get("wallet_id")
            try:
                wallet = PaymentWallet.objects.get(pk=wallet_id)
                wallet_name = wallet.name
                wallet.delete()
                cache.delete("admin_dashboard_metrics")
                messages.success(request, f"تم حذف محفظة «{wallet_name}» بنجاح.")
            except PaymentWallet.DoesNotExist:
                messages.error(request, "المحفظة غير موجودة.")
            return redirect("admin_dashboard")

        elif action == "toggle_wallet":
            wallet_id = request.POST.get("wallet_id")
            try:
                wallet = PaymentWallet.objects.get(pk=wallet_id)
                wallet.is_active = not wallet.is_active
                wallet.save(update_fields=["is_active"])
                status_text = "تفعيل" if wallet.is_active else "تعطيل"
                messages.success(request, f"تم {status_text} محفظة «{wallet.name}».")
            except PaymentWallet.DoesNotExist:
                messages.error(request, "المحفظة غير موجودة.")
            return redirect("admin_dashboard")

        elif action == "add_profession":
            name = (request.POST.get("name") or "").strip()
            icon = (request.POST.get("icon") or "").strip()

            if not name:
                messages.error(request, "يرجى كتابة اسم المهنة.")
            elif Profession.objects.filter(name__iexact=name).exists():
                messages.error(request, f"المهنة «{name}» موجودة بالفعل مسبقاً!")
            else:
                code = f"prof_{uuid.uuid4().hex[:12]}"
                prof = Profession.objects.create(
                    name=name,
                    icon=icon,
                    code=code,
                    is_active=True,
                )
                cache.delete("admin_dashboard_metrics")
                cache.delete("admin_profession_count_lookups")
                messages.success(request, f"تمت إضافة المهنة «{prof.name}» بنجاح!")
            return redirect("admin_dashboard")

        elif action == "add_specialization":
            name = (request.POST.get("name") or "").strip()
            icon = (request.POST.get("icon") or "").strip()
            description = (request.POST.get("description") or "").strip()

            if not name:
                messages.error(request, "يرجى كتابة اسم التخصص الأكاديمي.")
            elif Specialization.objects.filter(name__iexact=name).exists():
                messages.error(request, f"التخصص «{name}» موجود مسبقاً!")
            else:
                code = f"spec_{uuid.uuid4().hex[:12]}"
                spec = Specialization.objects.create(
                    name=name,
                    icon=icon,
                    code=code,
                    is_active=True,
                )
                cache.delete("admin_dashboard_metrics")
                messages.success(request, f"تمت إضافة التخصص الأكاديمي «{spec.name}» بنجاح!")
            return redirect("admin_dashboard")

    cache_key = "admin_dashboard_metrics"
    context = cache.get(cache_key)
    if context is None:
        from django.db.models import Q

        user_aggs = User.objects.aggregate(
            total_users=Count("id"),
            total_workers=Count("id", filter=Q(role=User.Roles.WORKER)),
            total_shops=Count("id", filter=Q(role=User.Roles.SHOP_OWNER)),
            total_institutions=Count("id", filter=Q(role=User.Roles.INSTITUTION)),
            pending_verifications=Count(
                "id",
                filter=Q(verification_status=User.VerificationStatus.PENDING, profile_completed=True),
            ),
        )
        worker_aggs = WorkerProfile.objects.aggregate(
            total_professional=Count("id", filter=Q(worker_type=WorkerProfile.WorkerType.PROFESSIONAL)),
            total_academic=Count("id", filter=Q(worker_type=WorkerProfile.WorkerType.ACADEMIC)),
        )
        job_aggs = Job.objects.aggregate(
            total_jobs=Count("id"),
            total_open_jobs=Count("id", filter=Q(status=Job.Status.OPEN)),
        )

        total_applications = Application.objects.count()
        total_seek = DirectJobSeekRequest.objects.count()

        professions = list(
            Profession.objects
            .annotate(c=Count("primary_workers"))
            .order_by("-c", "name")
        )
        any_job_professions_count = sum(1 for p in professions if p.is_any_job)
        all_active_professions = sorted([p for p in professions if p.is_active], key=lambda x: x.name)

        specializations = list(Specialization.objects.annotate(c=Count("primary_academics")).order_by("-c", "name"))
        institution_types = list(InstitutionType.objects.annotate(c=Count("institutions")).order_by("-c", "name"))
        activities = list(ShopActivity.objects.annotate(c=Count("shops")).order_by("-c", "name"))
        sub_jobs_total = ActivityRole.objects.count()

        context = {
            "total_users": user_aggs["total_users"] or 0,
            "total_workers": user_aggs["total_workers"] or 0,
            "total_professional": worker_aggs["total_professional"] or 0,
            "total_academic": worker_aggs["total_academic"] or 0,
            "total_shops": user_aggs["total_shops"] or 0,
            "total_institutions": user_aggs["total_institutions"] or 0,
            "total_jobs": job_aggs["total_jobs"] or 0,
            "total_open_jobs": job_aggs["total_open_jobs"] or 0,
            "total_applications": total_applications,
            "total_seek": total_seek,
            "pending_verifications": user_aggs["pending_verifications"] or 0,
            "any_job_professions_count": any_job_professions_count,
            "professions": professions,
            "all_active_professions": all_active_professions,
            "specializations": specializations,
            "institution_types": institution_types,
            "activities": activities,
            "sub_jobs_total": sub_jobs_total,
        }
        cache.set(cache_key, context, 60)

    # المحافظ وطلبات التوثيق والوظائف الفرعية تُجلب خارج الكاش لأنها قابلة للتغيير بشكل متكرر
    context = dict(context)
    context["wallets"] = PaymentWallet.objects.all().order_by("order", "name")
    context["pending_role_requests_count"] = ActivityRoleRequest.objects.filter(
        status=ActivityRoleRequest.Status.PENDING
    ).count()
    context["pending_verifications"] = (
        User.objects.exclude(is_staff=True, is_superuser=True)
        .filter(
            verification_status=User.VerificationStatus.PENDING,
            profile_completed=True,
        )
        .count()
    )

    return render(request, "admin/dashboard.html", context)


# ==============================================================================
#        شاشة إدارة الروابط: الوظائف الفرعية ↔ المهن / المهارات / التخصصات
# ==============================================================================
@staff_member_required
def admin_relations(request):
    """شاشة إدارة الربط متعدد الاتجاهات بين الوظائف الفرعية والمهن والمهارات والتخصصات.

    - تبويب لكل نوع مع فلترة وبحث.
    - لكل وظيفة فرعية: من ارتبطت به من مهن/تخصصات/مهارات، والعكس.
    - تحرير الروابط من أي اتجاه، بحيث يمكن ربط العنصر بأكثر من عنصر آخر.
    - تمييز الوظائف الفرعية غير المرتبطة بأي شيء لضمان وصولها للأشخاص المناسبين.
    """
    from collections import defaultdict
    from urllib.parse import urlencode

    from django.db.models import Q
    from django.urls import reverse

    from ..models import (
        ActivityRole,
        InstitutionType,
        Profession,
        ShopActivity,
        Skill,
        Specialization,
    )

    tab = request.GET.get("type", "roles")
    if tab not in {"roles", "professions", "skills", "specializations"}:
        tab = "roles"

    def back_url(**overrides):
        params = {"type": overrides.pop("type", tab)}
        for key in ("q", "link", "activity", "itype"):
            value = overrides.pop(key, request.GET.get(key))
            if value:
                params[key] = value
        for key, value in overrides.items():
            if value:
                params[key] = value
        return f"{reverse('admin_relations')}?{urlencode(params)}"

    # -------------------- حفظ الروابط --------------------
    if request.method == "POST":
        action = request.POST.get("action", "")
        try:
            if action == "save_role_links":
                role = ActivityRole.objects.get(pk=request.POST.get("role_id"))
                prof_ids = [i for i in request.POST.getlist("professions") if i.isdigit()]
                spec_ids = [i for i in request.POST.getlist("specializations") if i.isdigit()]
                skill_ids = [i for i in request.POST.getlist("skills") if i.isdigit()]
                skill_option_ids = [i for i in request.POST.getlist("skill_options") if i.isdigit()]

                role.professions.set(prof_ids)
                role.specializations.set(spec_ids)
                role.skills.set(skill_ids)
                role.skill_options.set(skill_option_ids)

                first_prof = role.professions.first()
                first_spec = role.specializations.first()
                first_skill = role.skills.first()
                ActivityRole.objects.filter(pk=role.pk).update(
                    profession_id=first_prof.pk if first_prof else None,
                    specialization_id=first_spec.pk if first_spec else None,
                    skill_id=first_skill.pk if first_skill else None,
                )
                cache.delete("admin_dashboard_metrics")
                messages.success(request, f"تم حفظ روابط الوظيفة الفرعية «{role.name}» بنجاح.")
                return redirect(back_url())

            entity_map = {
                "save_profession_links": ("profession", "professions", Profession, "المهنة"),
                "save_specialization_links": ("specialization", "specializations", Specialization, "التخصص"),
                "save_skill_links": ("skill", "skills", Skill, "المهارة"),
            }
            if action in entity_map:
                fk_name, m2m_name, model, label = entity_map[action]
                fk_attname = f"{fk_name}_id"
                obj = model.objects.get(pk=request.POST.get("entity_id"))
                role_ids = {int(i) for i in request.POST.getlist("roles") if i.isdigit()}

                current_ids = set(
                    ActivityRole.objects.filter(
                        Q(**{fk_attname: obj.pk}) | Q(**{f"{m2m_name}__pk": obj.pk})
                    ).values_list("pk", flat=True)
                )
                getattr(obj, "linked_roles").set(role_ids)

                affected = list(
                    ActivityRole.objects.filter(pk__in=current_ids | role_ids).prefetch_related(m2m_name)
                )
                for role in affected:
                    related = list(getattr(role, m2m_name).all())
                    setattr(role, fk_attname, related[0].pk if related else None)
                if affected:
                    ActivityRole.objects.bulk_update(affected, [fk_name])

                cache.delete("admin_dashboard_metrics")
                messages.success(request, f"تم حفظ روابط {label} «{obj}» بنجاح.")
                return redirect(back_url())
        except (ActivityRole.DoesNotExist, Profession.DoesNotExist, Specialization.DoesNotExist, Skill.DoesNotExist):
            messages.error(request, "العنصر المطلوب غير موجود، ربما تم حذفه.")
        except Exception as exc:  # noqa: BLE001
            messages.error(request, f"تعذر حفظ الروابط: {exc}")
        return redirect(back_url())

    # -------------------- جلب البيانات وبناء العلاقات --------------------
    roles = list(
        ActivityRole.objects.select_related(
            "activity", "institution_type", "profession", "specialization", "skill",
        )
        .prefetch_related("professions", "specializations", "skills")
        .order_by("name")
    )
    professions = list(Profession.objects.select_related("category").order_by("name"))
    specializations = list(
        Specialization.objects.select_related("college").prefetch_related("skills").order_by("name")
    )
    skills = list(
        Skill.objects.exclude(code__startswith="opt_")
        .prefetch_related("specializations", "professions", "skill_options")
        .order_by("name")
    )

    prof_roles = defaultdict(list)
    spec_roles = defaultdict(list)
    skill_roles = defaultdict(list)
    role_rows = []
    for role in roles:
        profs = role.linked_profession_objs()
        specs = role.linked_specialization_objs()
        role_skills = role.linked_skill_objs()
        row = {
            "role": role,
            "professions": profs,
            "specializations": specs,
            "skills": role_skills,
            "linked": bool(profs or specs or role_skills),
        }
        role_rows.append(row)
        for item in profs:
            prof_roles[item.pk].append(role)
        for item in specs:
            spec_roles[item.pk].append(role)
        for item in role_skills:
            skill_roles[item.pk].append(role)

    q = (request.GET.get("q") or "").strip()
    q_lower = q.lower()
    link_filter = request.GET.get("link", "all")
    activity_filter = request.GET.get("activity") or ""
    itype_filter = request.GET.get("itype") or ""

    def role_matches(row):
        role = row["role"]
        if link_filter == "linked" and not row["linked"]:
            return False
        if link_filter == "unlinked" and row["linked"]:
            return False
        if activity_filter and str(role.activity_id or "") != activity_filter:
            return False
        if itype_filter and str(role.institution_type_id or "") != itype_filter:
            return False
        if q_lower:
            haystack = " ".join([
                role.name or "",
                role.owner_name() or "",
                *(p.name for p in row["professions"]),
                *(s.name for s in row["specializations"]),
                *(s.name for s in row["skills"]),
            ]).lower()
            if q_lower not in haystack:
                return False
        return True

    filtered_role_rows = [row for row in role_rows if role_matches(row)]

    def passes_link_filter(linked):
        if link_filter == "linked":
            return bool(linked)
        if link_filter == "unlinked":
            return not linked
        return True

    def entity_matches(name, linked_roles, extra_names=()):
        if q_lower:
            haystack = " ".join([name or "", *extra_names, *(r.name for r in linked_roles)]).lower()
            if q_lower not in haystack:
                return False
        return True

    profession_rows = []
    for profession in professions:
        linked = prof_roles.get(profession.pk, [])
        if not passes_link_filter(linked):
            continue
        if not entity_matches(profession.name, linked, [profession.category.name if profession.category else ""]):
            continue
        profession_rows.append({"obj": profession, "roles": linked, "linked": bool(linked)})

    specialization_rows = []
    for specialization in specializations:
        linked = spec_roles.get(specialization.pk, [])
        if not passes_link_filter(linked):
            continue
        if not entity_matches(specialization.name, linked, [specialization.college.name if specialization.college else ""]):
            continue
        specialization_rows.append({
            "obj": specialization,
            "roles": linked,
            "skills": list(specialization.skills.all()),
            "linked": bool(linked),
        })

    skill_rows = []
    for skill in skills:
        linked = skill_roles.get(skill.pk, [])
        if not passes_link_filter(linked):
            continue
        if not entity_matches(skill.name, linked):
            continue
        skill_rows.append({
            "obj": skill,
            "roles": linked,
            "specializations": list(skill.specializations.all()),
            "professions": list(skill.professions.all()),
            "linked": bool(linked),
        })

    # -------------------- محرر الروابط --------------------
    edit_id = request.GET.get("edit") or ""
    edit_role = edit_profession = edit_specialization = edit_skill = None
    edit_role_selected = {}
    edit_entity_selected_roles = set()

    if edit_id.isdigit():
        edit_pk = int(edit_id)
        if tab == "roles":
            edit_role = ActivityRole.objects.filter(pk=edit_pk).first()
            if edit_role:
                edit_role_selected = {
                    "professions": {p.pk for p in edit_role.linked_profession_objs()},
                    "specializations": {s.pk for s in edit_role.linked_specialization_objs()},
                    "skills": {s.pk for s in edit_role.linked_skill_objs()},
                    "skill_options": {o.pk for o in edit_role.skill_options.all()},
                }
        elif tab == "professions":
            edit_profession = Profession.objects.filter(pk=edit_pk).first()
            if edit_profession:
                edit_entity_selected_roles = set(
                    ActivityRole.objects.filter(
                        Q(profession_id=edit_profession.pk) | Q(professions__pk=edit_profession.pk)
                    ).values_list("pk", flat=True)
                )
        elif tab == "specializations":
            edit_specialization = Specialization.objects.filter(pk=edit_pk).first()
            if edit_specialization:
                edit_entity_selected_roles = set(
                    ActivityRole.objects.filter(
                        Q(specialization_id=edit_specialization.pk) | Q(specializations__pk=edit_specialization.pk)
                    ).values_list("pk", flat=True)
                )
        elif tab == "skills":
            edit_skill = Skill.objects.filter(pk=edit_pk).first()
            if edit_skill:
                edit_entity_selected_roles = set(
                    ActivityRole.objects.filter(
                        Q(skill_id=edit_skill.pk) | Q(skills__pk=edit_skill.pk)
                    ).values_list("pk", flat=True)
                )

    # -------------------- مؤشرات الملخص --------------------
    linked_roles_count = sum(1 for row in role_rows if row["linked"])
    summary = {
        "roles": len(roles),
        "roles_linked": linked_roles_count,
        "roles_unlinked": len(roles) - linked_roles_count,
        "professions": len(professions),
        "professions_linked": sum(1 for p in professions if prof_roles.get(p.pk)),
        "skills": len(skills),
        "skills_linked": sum(1 for s in skills if skill_roles.get(s.pk)),
        "specializations": len(specializations),
        "specializations_linked": sum(1 for s in specializations if spec_roles.get(s.pk)),
    }

    context = {
        "tab": tab,
        "q": q,
        "link_filter": link_filter,
        "activity_filter": activity_filter,
        "itype_filter": itype_filter,
        "activities": ShopActivity.objects.filter(is_active=True).order_by("name"),
        "institution_types": InstitutionType.objects.filter(is_active=True).order_by("name"),
        "role_rows": filtered_role_rows,
        "profession_rows": profession_rows,
        "specialization_rows": specialization_rows,
        "skill_rows": skill_rows,
        "all_roles": roles,
        "all_professions": professions,
        "all_specializations": specializations,
        "all_skills": skills,
        "edit_role": edit_role,
        "edit_profession": edit_profession,
        "edit_specialization": edit_specialization,
        "edit_skill": edit_skill,
        "edit_role_selected": edit_role_selected,
        "edit_entity_selected_roles": edit_entity_selected_roles,
        "summary": summary,
    }
    return render(request, "admin/relations.html", context)


@login_required
def rate_user(request, username):
    if not request.user.is_verified():
        messages.warning(request, "يجب توثيق حسابك أولاً قبل التقييم.")
        return redirect("accounts:dashboard")
    from django.shortcuts import get_object_or_404, redirect
    from django.contrib import messages
    from django.contrib.auth import get_user_model
    User = get_user_model()
    target = get_object_or_404(User.objects.select_related("worker_profile", "shop_profile", "institution_profile"), username=username)
    if target == request.user:
        messages.error(request, "لا يمكنك تقييم نفسك")
        return redirect("accounts:profile_detail", username=username)
    if request.method == "POST":
        form = RatingForm(request.POST)
        if form.is_valid():
            from ..models import Rating

            cd = form.cleaned_data
            _, created = Rating.objects.update_or_create(
                from_user=request.user,
                to_user=target,
                defaults={
                    "score": cd["score"],
                    "reason": cd["reason"],
                    "comment": cd.get("comment", ""),
                },
            )
            if created:
                messages.success(request, "تم حفظ التقييم")
            else:
                messages.info(request, "تم تحديث تقييمك لهذا الشخص")
            return redirect("accounts:profile_detail", username=username)
    else:
        form = RatingForm()
    return render(request, "accounts/rate_user.html", {"form": form, "target": target})


# ==============================================================================
#                 إحصائيات انتشار المنصة (كيف تعرفت على المنصة)
# ==============================================================================
@staff_member_required
def discovery_stats_view(request):
    """
    شاشة إحصائيات انتشار المنصة:
    عرض أعداد ونسب المستخدمين المسجلين حسب كل وسيلة تعرف على المنصة مع تفاصيل ورسوم بيانية.
    """
    from django.db.models import Q
    from datetime import timedelta

    if request.method == "POST":
        action = request.POST.get("action")
        if action == "add_source":
            name = (request.POST.get("name") or "").strip()
            icon = (request.POST.get("icon") or "🌐").strip()
            order = int(request.POST.get("order") or 0)
            if not name:
                messages.error(request, "يرجى إدخال اسم الوسيلة.")
            elif PlatformDiscoverySource.objects.filter(name__iexact=name).exists():
                messages.error(request, f"الوسيلة «{name}» موجودة بالفعل.")
            else:
                PlatformDiscoverySource.objects.create(name=name, icon=icon, order=order, is_active=True)
                messages.success(request, f"تمت إضافة الوسيلة «{name}» بنجاح.")
            return redirect("accounts:admin_discovery_stats")
        elif action == "toggle_source":
            source_id = request.POST.get("source_id")
            source = get_object_or_404(PlatformDiscoverySource, pk=source_id)
            source.is_active = not source.is_active
            source.save(update_fields=["is_active"])
            status_text = "تفعيل" if source.is_active else "تعطيل"
            messages.success(request, f"تم {status_text} الوسيلة «{source.name}» بنجاح.")
            return redirect("accounts:admin_discovery_stats")
        elif action == "delete_source":
            source_id = request.POST.get("source_id")
            source = get_object_or_404(PlatformDiscoverySource, pk=source_id)
            source_name = source.name
            source.delete()
            messages.success(request, f"تم حذف الوسيلة «{source_name}» بنجاح.")
            return redirect("accounts:admin_discovery_stats")

    # Filters
    period = request.GET.get("period", "all")
    role_filter = request.GET.get("role", "all")
    now = timezone.now()

    users_qs = User.objects.all()

    if period == "today":
        start_of_day = now.replace(hour=0, minute=0, second=0, microsecond=0)
        users_qs = users_qs.filter(date_joined__gte=start_of_day)
    elif period == "week":
        users_qs = users_qs.filter(date_joined__gte=now - timedelta(days=7))
    elif period == "month":
        users_qs = users_qs.filter(date_joined__gte=now - timedelta(days=30))

    if role_filter in (User.Roles.WORKER, User.Roles.SHOP_OWNER, User.Roles.INSTITUTION):
        users_qs = users_qs.filter(role=role_filter)

    total_filtered_users = users_qs.count()

    sources = list(PlatformDiscoverySource.objects.all().order_by("order", "id"))
    sources_stats = []
    total_with_source = 0

    for s in sources:
        s_users = users_qs.filter(discovery_source=s)
        cnt = s_users.count()
        total_with_source += cnt
        workers_cnt = s_users.filter(role=User.Roles.WORKER).count()
        shops_cnt = s_users.filter(role=User.Roles.SHOP_OWNER).count()
        insts_cnt = s_users.filter(role=User.Roles.INSTITUTION).count()
        pct = round((cnt / total_filtered_users * 100), 1) if total_filtered_users > 0 else 0
        sources_stats.append({
            "source": s,
            "count": cnt,
            "percentage": pct,
            "workers_count": workers_cnt,
            "shops_count": shops_cnt,
            "institutions_count": insts_cnt,
        })

    # Users without a registered discovery source
    unspecified_count = users_qs.filter(discovery_source__isnull=True).count()
    unspecified_pct = round((unspecified_count / total_filtered_users * 100), 1) if total_filtered_users > 0 else 0

    sources_stats.sort(key=lambda x: x["count"], reverse=True)

    recent_users = users_qs.select_related(
        "discovery_source", "worker_profile", "shop_profile", "institution_profile"
    ).order_by("-date_joined")[:30]

    context = {
        "total_users": total_filtered_users,
        "total_with_source": total_with_source,
        "unspecified_count": unspecified_count,
        "unspecified_pct": unspecified_pct,
        "sources_stats": sources_stats,
        "sources": sources,
        "period": period,
        "role_filter": role_filter,
        "recent_users": recent_users,
    }
    return render(request, "admin/discovery_stats.html", context)


# ==============================================================================
#                 نظام النشر والإحالات والمكافآت (Referral Program)
# ==============================================================================
@staff_member_required
def referrals_dashboard_view(request):
    """
    شاشة إدارة نظام النشر والإحالات:
    - فرز التسجيلات حسب رقم هاتف الناشر
    - إظهار العداد لكل شخص
    - إمكانية تهيئة العداد (تصفيره) بعد منحه الجائزة / باقة الاشتراك
    - إمكانية الحذف لسجل فردي أو للناشر بالكامل
    """
    from django.db.models import Q
    from collections import defaultdict
    from datetime import timedelta

    settings = PlatformSettings.get_settings()
    target_count = settings.referral_reward_target or 5

    if request.method == "POST":
        action = request.POST.get("action")

        if action == "update_target":
            try:
                new_target = int(request.POST.get("target_count") or 5)
                if new_target > 0:
                    settings.referral_reward_target = new_target
                    settings.save(update_fields=["referral_reward_target"])
                    target_count = new_target
                    messages.success(request, f"تم تحديث العدد المطلوب للحصول على باقة الاشتراك إلى {new_target} تسجيلات.")
            except ValueError:
                messages.error(request, "يرجى إدخال رقم صحيح.")
            return redirect("accounts:admin_referrals")

        elif action == "reset_counter":
            # تهيئة العداد بعد منحه الجائزة
            referrer_phone = (request.POST.get("referrer_phone") or "").strip()
            reward_notes = (request.POST.get("reward_notes") or "").strip()
            plan_id = request.POST.get("plan_id")

            if not referrer_phone:
                messages.error(request, "رقم هاتف الناشر غير محدد.")
                return redirect("accounts:admin_referrals")

            active_records = ReferralRecord.objects.filter(
                referrer_phone=referrer_phone, is_counter_reset=False
            )
            count = active_records.count()
            now = timezone.now()

            with transaction.atomic():
                active_records.update(
                    is_counter_reset=True,
                    reward_granted=True,
                    reward_granted_at=now,
                    reward_notes=reward_notes or "تم تسليم الجائزة وتصفير العداد",
                )

                granted_sub_msg = ""
                if plan_id:
                    plan = SubscriptionPlan.objects.filter(pk=plan_id).first()
                    digits = re.sub(r"\D", "", referrer_phone)
                    referrer_user = User.objects.filter(
                        Q(username=digits) | Q(phone__endswith=digits[-9:] if len(digits) >= 9 else digits)
                    ).first()
                    if plan and referrer_user:
                        end_date = now + timedelta(days=plan.duration_days)
                        UserSubscription.objects.create(
                            user=referrer_user,
                            plan=plan,
                            start_date=now,
                            end_date=end_date,
                            status=UserSubscription.Status.ACTIVE,
                            is_paid=True,
                            notes=f"مكافأة نظام النشر (دعوة {count} مستخدمين)",
                        )
                        referrer_user.is_subscribed = True
                        referrer_user.subscription_expires_at = end_date
                        referrer_user.save(update_fields=["is_subscribed", "subscription_expires_at"])
                        granted_sub_msg = f" وتم تفعيل باقة «{plan.name}» لحسابه بنجاح!"

            messages.success(
                request,
                f"تمت تهيئة العداد بنجاح للناشر ({referrer_phone}) بعد توثيق {count} تسجيلات{granted_sub_msg}."
            )
            return redirect("accounts:admin_referrals")

        elif action == "delete_referrer":
            referrer_phone = (request.POST.get("referrer_phone") or "").strip()
            if referrer_phone:
                deleted_cnt, _ = ReferralRecord.objects.filter(referrer_phone=referrer_phone).delete()
                messages.success(request, f"تم حذف جميع سجلات الناشر ({referrer_phone}) وعددهم {deleted_cnt} سجل.")
            return redirect("accounts:admin_referrals")

        elif action == "delete_record":
            record_id = request.POST.get("record_id")
            rec = get_object_or_404(ReferralRecord, pk=record_id)
            ref_phone = rec.referrer_phone
            rec.delete()
            messages.success(request, "تم حذف سجل الإحالة بنجاح.")
            return redirect("accounts:admin_referrals")

    q = (request.GET.get("q") or "").strip()
    status_filter = request.GET.get("status", "all")

    all_records = ReferralRecord.objects.select_related(
        "referred_user",
        "referred_user__worker_profile",
        "referred_user__shop_profile",
        "referred_user__institution_profile",
    ).order_by("-created_at")

    if q:
        all_records = all_records.filter(
            Q(referrer_phone__icontains=q) |
            Q(referrer_name__icontains=q) |
            Q(referred_user__full_name__icontains=q) |
            Q(referred_user__phone__icontains=q)
        )

    grouped = defaultdict(lambda: {
        "phone": "",
        "name": "",
        "active_count": 0,
        "rewarded_count": 0,
        "total_count": 0,
        "last_registered_at": None,
        "records": [],
    })

    for rec in all_records:
        phone = rec.referrer_phone
        data = grouped[phone]
        data["phone"] = phone
        if rec.referrer_name and not data["name"]:
            data["name"] = rec.referrer_name
        data["total_count"] += 1
        if not rec.is_counter_reset:
            data["active_count"] += 1
        else:
            data["rewarded_count"] += 1
        if not data["last_registered_at"] or rec.created_at > data["last_registered_at"]:
            data["last_registered_at"] = rec.created_at
        data["records"].append(rec)

    referrers_list = []
    total_unique_referrers = len(grouped)
    total_referred_users = sum(g["total_count"] for g in grouped.values())
    qualified_count = 0
    total_rewards_given = 0

    for phone, g in grouped.items():
        digits = re.sub(r"\D", "", phone)
        user_match = None
        if digits:
            user_match = User.objects.filter(
                Q(username=digits) | Q(phone__endswith=digits[-9:] if len(digits) >= 9 else digits)
            ).first()

        target_reached = g["active_count"] >= target_count
        if target_reached:
            qualified_count += 1
        total_rewards_given += g["rewarded_count"]

        pct = min(100, int((g["active_count"] / target_count) * 100)) if target_count > 0 else 100

        item = {
            "phone": phone,
            "name": g["name"] or (user_match.display_name if user_match else "بدون اسم"),
            "active_count": g["active_count"],
            "rewarded_count": g["rewarded_count"],
            "total_count": g["total_count"],
            "last_registered_at": g["last_registered_at"],
            "target_reached": target_reached,
            "progress_pct": pct,
            "user_match": user_match,
            "records": g["records"],
        }

        if status_filter == "target_reached" and not target_reached:
            continue
        if status_filter == "active" and (g["active_count"] == 0 or target_reached):
            continue
        if status_filter == "rewarded" and g["rewarded_count"] == 0:
            continue

        referrers_list.append(item)

    referrers_list.sort(key=lambda x: (x["target_reached"], x["active_count"], x["total_count"]), reverse=True)
    available_plans = SubscriptionPlan.objects.all().order_by("price")

    context = {
        "referrers": referrers_list,
        "total_unique_referrers": total_unique_referrers,
        "total_referred_users": total_referred_users,
        "qualified_count": qualified_count,
        "total_rewards_given": total_rewards_given,
        "target_count": target_count,
        "q": q,
        "status_filter": status_filter,
        "available_plans": available_plans,
    }
    return render(request, "admin/referrals_dashboard.html", context)


# ==============================================================================
#        طلبات إضافة وظائف فرعية جديدة للأنشطة والمؤسسات
# ==============================================================================
@login_required
def request_activity_role(request):
    """إرسال طلب إضافة وظيفة فرعية جديدة للمحل أو المؤسسة التعليمية."""
    if request.method != "POST":
        return redirect("accounts:dashboard")

    user = request.user
    name = (request.POST.get("name") or "").strip()
    description = (request.POST.get("description") or "").strip()

    if not name:
        messages.error(request, "يرجى كتابة مسمى الوظيفة الفرعية.")
        return redirect("accounts:profile_detail", username=user.username)

    shop = None
    institution = None
    activity = None
    institution_type = None

    if user.role == User.Roles.SHOP_OWNER:
        shop = getattr(user, "shop_profile", None)
        if not shop or not shop.activity:
            messages.error(request, "لا يمكن تقديم طلب: لم يتم تحديد نشاط المحل.")
            return redirect("accounts:profile_detail", username=user.username)
        activity = shop.activity
    elif user.role == User.Roles.INSTITUTION:
        institution = getattr(user, "institution_profile", None)
        if not institution or not institution.institution_type:
            messages.error(request, "لا يمكن تقديم طلب: لم يتم تحديد نوع الجهة التعليمية.")
            return redirect("accounts:profile_detail", username=user.username)
        institution_type = institution.institution_type
    else:
        messages.error(request, "تقديم طلبات الوظائف الفرعية متاح لأصحاب المحلات والمؤسسات التعليمية فقط.")
        return redirect("accounts:dashboard")

    # فحص ما إذا كانت الوظيفة موجودة مسبقاً لهذا النشاط
    existing_role = False
    if activity:
        existing_role = ActivityRole.objects.filter(
            Q(activity=activity) | Q(activities=activity),
            name__iexact=name,
        ).exists()
    elif institution_type:
        existing_role = ActivityRole.objects.filter(
            Q(institution_type=institution_type) | Q(institution_types=institution_type),
            name__iexact=name,
        ).exists()

    if existing_role:
        messages.warning(request, f"الوظيفة الفرعية «{name}» موجودة بالفعل ضمن هذا النشاط.")
        return redirect("accounts:profile_detail", username=user.username)

    # فحص وجود طلب معلق مسبقاً بنفس الاسم
    pending_exists = ActivityRoleRequest.objects.filter(
        user=user,
        name__iexact=name,
        status=ActivityRoleRequest.Status.PENDING,
    ).exists()
    if pending_exists:
        messages.warning(request, f"لديك طلب سابق بالوظيفة «{name}» قيد المراجعة حالياً من قبل الإدارة.")
        return redirect("accounts:profile_detail", username=user.username)

    ActivityRoleRequest.objects.create(
        user=user,
        shop=shop,
        institution=institution,
        activity=activity,
        institution_type=institution_type,
        name=name,
        description=description,
    )
    messages.success(request, f"تم إرسال طلب إضافة الوظيفة «{name}» بنجاح! الى الإدارة.")
    return redirect("accounts:profile_detail", username=user.username)


@staff_member_required
def admin_role_requests(request):
    """شاشة إدارة ومراجعة طلبات الوظائف الفرعية للأنشطة والمؤسسات."""
    if request.method == "POST":
        action = request.POST.get("action")
        req_id = request.POST.get("request_id")
        try:
            req_obj = ActivityRoleRequest.objects.select_related(
                "shop", "institution", "activity", "institution_type", "user"
            ).get(pk=req_id)

            if action == "approve":
                role_name = (request.POST.get("name") or req_obj.name).strip()
                role_desc = (request.POST.get("description") or req_obj.description).strip()
                admin_notes = (request.POST.get("admin_notes") or "").strip()

                role = None
                if req_obj.activity:
                    role = ActivityRole.objects.filter(
                        Q(activity=req_obj.activity) | Q(activities=req_obj.activity),
                        name__iexact=role_name,
                    ).first()
                    if not role:
                        role = ActivityRole.objects.create(
                            name=role_name,
                            description=role_desc,
                            activity=req_obj.activity,
                            is_active=True,
                        )
                    role.activities.add(req_obj.activity)
                    if req_obj.shop:
                        role.shops.add(req_obj.shop)
                elif req_obj.institution_type:
                    role = ActivityRole.objects.filter(
                        Q(institution_type=req_obj.institution_type) | Q(institution_types=req_obj.institution_type),
                        name__iexact=role_name,
                    ).first()
                    if not role:
                        role = ActivityRole.objects.create(
                            name=role_name,
                            description=role_desc,
                            institution_type=req_obj.institution_type,
                            is_active=True,
                        )
                    role.institution_types.add(req_obj.institution_type)
                    if req_obj.institution:
                        role.institutions.add(req_obj.institution)

                req_obj.name = role_name
                req_obj.description = role_desc
                req_obj.status = ActivityRoleRequest.Status.APPROVED
                req_obj.admin_notes = admin_notes
                req_obj.created_role = role
                req_obj.save()

                messages.success(request, f"تم اعتماد الطلب وتفعيل الوظيفة الفرعية «{role_name}» بنجاح!")

            elif action == "reject":
                admin_notes = (request.POST.get("admin_notes") or "").strip()
                req_obj.status = ActivityRoleRequest.Status.REJECTED
                req_obj.admin_notes = admin_notes
                req_obj.save()
                messages.warning(request, f"تم رفض طلب الوظيفة الفرعية «{req_obj.name}».")

            elif action == "delete":
                name = req_obj.name
                req_obj.delete()
                messages.info(request, f"تم حذف الطلب «{name}».")

        except ActivityRoleRequest.DoesNotExist:
            messages.error(request, "الطلب المحدد غير موجود.")
        except Exception as exc:  # noqa: BLE001
            messages.error(request, f"حدث خطأ أثناء معالجة الطلب: {exc}")

        return redirect("admin_role_requests")

    status_filter = (request.GET.get("status") or "").strip()
    target_type = (request.GET.get("type") or "").strip()
    q = (request.GET.get("q") or "").strip()

    qs = ActivityRoleRequest.objects.select_related(
        "user", "shop", "institution", "activity", "institution_type", "created_role"
    ).order_by("-created_at")

    if status_filter:
        qs = qs.filter(status=status_filter)
    if target_type == "shop":
        qs = qs.filter(shop__isnull=False)
    elif target_type == "institution":
        qs = qs.filter(institution__isnull=False)
    if q:
        qs = qs.filter(
            Q(name__icontains=q)
            | Q(description__icontains=q)
            | Q(user__username__icontains=q)
            | Q(user__first_name__icontains=q)
            | Q(user__last_name__icontains=q)
            | Q(shop__shop_name__icontains=q)
            | Q(institution__institution_name__icontains=q)
            | Q(activity__name__icontains=q)
            | Q(institution_type__name__icontains=q)
        )

    all_count = ActivityRoleRequest.objects.count()
    pending_count = ActivityRoleRequest.objects.filter(status=ActivityRoleRequest.Status.PENDING).count()
    approved_count = ActivityRoleRequest.objects.filter(status=ActivityRoleRequest.Status.APPROVED).count()
    rejected_count = ActivityRoleRequest.objects.filter(status=ActivityRoleRequest.Status.REJECTED).count()

    context = {
        "requests": qs,
        "status_filter": status_filter,
        "target_type": target_type,
        "q": q,
        "all_count": all_count,
        "pending_count": pending_count,
        "approved_count": approved_count,
        "rejected_count": rejected_count,
    }
    return render(request, "admin/role_requests.html", context)


@staff_member_required
def admin_subscriptions_view(request):
    """شاشة موحدة لإدارة اشتراكات المستخدمين ومنح الباقات حسب الفئة."""
    from datetime import timedelta
    from django.core.paginator import Paginator
    from django.db.models import Q

    if request.method == "POST":
        action = request.POST.get("action")
        user_id = request.POST.get("user_id")
        next_url = request.POST.get("next") or reverse("admin_subscriptions")
        if not next_url.startswith("/"):
            next_url = reverse("admin_subscriptions")

        if action == "update_profile_limits":
            ps = PlatformSettings.get_settings()
            for field in (
                "complete_profile_after_job_posts",
                "complete_profile_after_profile_opens",
                "complete_profile_after_job_requests",
                "complete_profile_after_job_opens",
            ):
                raw_val = (request.POST.get(field) or "0").strip()
                try:
                    val = max(0, int(raw_val))
                except (TypeError, ValueError):
                    val = 0
                setattr(ps, field, val)
            ps.save(update_fields=[
                "complete_profile_after_job_posts",
                "complete_profile_after_profile_opens",
                "complete_profile_after_job_requests",
                "complete_profile_after_job_opens",
            ])
            messages.success(request, "تم حفظ حدود الاستخدام قبل إكمال البيانات بنجاح.")
            return redirect(next_url)

        target_user = User.objects.filter(
            pk=user_id, is_staff=False, is_superuser=False
        ).select_related("worker_profile").first()

        if not target_user:
            messages.error(request, "المستخدم غير موجود.")
            return redirect(next_url)

        if action == "grant_plan":
            plan_id = request.POST.get("plan_id")
            if not plan_id:
                messages.error(request, f"يرجى اختيار باقة للمستخدم ({target_user.display_name}) قبل الحفظ.")
                return redirect(next_url)

            plan = SubscriptionPlan.objects.filter(pk=plan_id).first()
            if not plan:
                messages.error(request, "الباقة المختارة غير موجودة.")
                return redirect(next_url)

            if not plan.matches_user(target_user):
                messages.error(
                    request,
                    f"الباقة «{plan.name}» غير مخصصة لفئة المستخدم ({target_user.display_name}).",
                )
                return redirect(next_url)

            now = timezone.now()
            end_date = now + timedelta(days=max(1, plan.duration_days))
            with transaction.atomic():
                UserSubscription.objects.filter(
                    user=target_user,
                    status=UserSubscription.Status.ACTIVE,
                ).update(status=UserSubscription.Status.CANCELLED)

                UserSubscription.objects.create(
                    user=target_user,
                    plan=plan,
                    start_date=now,
                    end_date=end_date,
                    status=UserSubscription.Status.ACTIVE,
                    is_paid=True,
                    notes="تم منح الباقة من شاشة إدارة اشتراكات المستخدمين",
                )
                target_user.free_jobs_quota = 0
                target_user.free_seek_quota = 0
                target_user.free_posts_quota = 0
                target_user.free_unlocks_quota = 0
                target_user.free_trial_expires_at = None
                target_user.save(update_fields=[
                    "free_jobs_quota",
                    "free_seek_quota",
                    "free_posts_quota",
                    "free_unlocks_quota",
                    "free_trial_expires_at",
                ])

            messages.success(
                request,
                f"تم منح باقة «{plan.name}» للمستخدم ({target_user.display_name}) بنجاح لمدة {plan.duration_days} يوم.",
            )
            return redirect(next_url)

        elif action == "cancel_sub":
            with transaction.atomic():
                active_subs = list(
                    UserSubscription.objects.filter(
                        user=target_user,
                        status=UserSubscription.Status.ACTIVE,
                    )
                )
                for sub in active_subs:
                    sub.status = UserSubscription.Status.CANCELLED
                    sub.save()
                if not active_subs:
                    target_user.is_subscribed = False
                    target_user.subscription_expires_at = None
                    target_user.save(update_fields=["is_subscribed", "subscription_expires_at"])

            messages.success(request, f"تم إلغاء الاشتراك النشط للمستخدم ({target_user.display_name}).")
            return redirect(next_url)

    # ---------- الفلاتر والعدادات ----------
    category = (request.GET.get("category") or "all").strip()
    status_filter = (request.GET.get("status") or "all").strip()
    q = (request.GET.get("q") or "").strip()

    base_users = User.objects.filter(is_staff=False, is_superuser=False)
    now = timezone.now()

    counts = {
        "all": base_users.count(),
        "professional": base_users.filter(role=User.Roles.WORKER).exclude(
            worker_profile__worker_type=WorkerProfile.WorkerType.ACADEMIC
        ).count(),
        "academic": base_users.filter(
            role=User.Roles.WORKER,
            worker_profile__worker_type=WorkerProfile.WorkerType.ACADEMIC,
        ).count(),
        "shop_owner": base_users.filter(role=User.Roles.SHOP_OWNER).count(),
        "institution": base_users.filter(role=User.Roles.INSTITUTION).count(),
    }

    users_qs = base_users.select_related(
        "worker_profile", "shop_profile", "institution_profile"
    ).order_by("-date_joined")

    if category == "professional":
        users_qs = users_qs.filter(role=User.Roles.WORKER).exclude(
            worker_profile__worker_type=WorkerProfile.WorkerType.ACADEMIC
        )
    elif category == "academic":
        users_qs = users_qs.filter(
            role=User.Roles.WORKER,
            worker_profile__worker_type=WorkerProfile.WorkerType.ACADEMIC,
        )
    elif category == "shop_owner":
        users_qs = users_qs.filter(role=User.Roles.SHOP_OWNER)
    elif category == "institution":
        users_qs = users_qs.filter(role=User.Roles.INSTITUTION)
    else:
        category = "all"

    if status_filter == "subscribed":
        users_qs = users_qs.filter(
            subscriptions__status=UserSubscription.Status.ACTIVE,
            subscriptions__end_date__gte=now,
        ).distinct()
    elif status_filter == "unsubscribed":
        users_qs = users_qs.exclude(
            subscriptions__status=UserSubscription.Status.ACTIVE,
            subscriptions__end_date__gte=now,
        )

    if q:
        users_qs = users_qs.filter(
            Q(full_name__icontains=q)
            | Q(username__icontains=q)
            | Q(phone__icontains=q)
            | Q(city__icontains=q)
            | Q(shop_profile__shop_name__icontains=q)
            | Q(institution_profile__institution_name__icontains=q)
        )

    filtered_count = users_qs.count()
    paginator = Paginator(users_qs, 30)
    page_obj = paginator.get_page(request.GET.get("page"))

    # الباقات المناسبة لكل فئة
    all_plans = list(
        SubscriptionPlan.objects.filter(is_active=True).order_by("order", "price", "duration_days")
    )
    plans_by_cat = {
        "professional": [
            p for p in all_plans if p.target_role in (
                SubscriptionPlan.TargetRole.ALL,
                SubscriptionPlan.TargetRole.WORKER,
                SubscriptionPlan.TargetRole.PROFESSIONAL,
            )
        ],
        "academic": [
            p for p in all_plans if p.target_role in (
                SubscriptionPlan.TargetRole.ALL,
                SubscriptionPlan.TargetRole.WORKER,
                SubscriptionPlan.TargetRole.ACADEMIC,
            )
        ],
        "shop_owner": [
            p for p in all_plans if p.target_role in (
                SubscriptionPlan.TargetRole.ALL,
                SubscriptionPlan.TargetRole.EMPLOYER,
                SubscriptionPlan.TargetRole.SHOP_OWNER,
            )
        ],
        "institution": [
            p for p in all_plans if p.target_role in (
                SubscriptionPlan.TargetRole.ALL,
                SubscriptionPlan.TargetRole.EMPLOYER,
                SubscriptionPlan.TargetRole.INSTITUTION,
            )
        ],
    }

    # جلب الاشتراك النشط الحالي لمستخدمي الصفحة الحالية دفعة واحدة
    page_user_ids = [u.id for u in page_obj.object_list]
    active_subs_map = {}
    for sub in (
        UserSubscription.objects.filter(
            user_id__in=page_user_ids,
            status=UserSubscription.Status.ACTIVE,
            end_date__gte=now,
        )
        .select_related("plan")
        .order_by("user_id", "-end_date")
    ):
        if sub.user_id not in active_subs_map:
            active_subs_map[sub.user_id] = sub

    rows = []
    for u in page_obj.object_list:
        if u.role == User.Roles.WORKER:
            wp = getattr(u, "worker_profile", None)
            if wp and wp.worker_type == WorkerProfile.WorkerType.ACADEMIC:
                cat_key = "academic"
                cat_label = "أكاديمي"
                cat_badge = "cat-academic"
            else:
                cat_key = "professional"
                cat_label = "مهني / حرفي"
                cat_badge = "cat-professional"
        elif u.role == User.Roles.SHOP_OWNER:
            cat_key = "shop_owner"
            cat_label = "صاحب محل"
            cat_badge = "cat-shop"
        else:
            cat_key = "institution"
            cat_label = "مؤسسة تعليمية"
            cat_badge = "cat-institution"

        active_sub = active_subs_map.get(u.id)
        rows.append({
            "user": u,
            "cat_key": cat_key,
            "cat_label": cat_label,
            "cat_badge": cat_badge,
            "active_sub": active_sub,
            "plans": plans_by_cat[cat_key],
        })

    context = {
        "rows": rows,
        "page_obj": page_obj,
        "category": category,
        "status_filter": status_filter,
        "q": q,
        "counts": counts,
        "filtered_count": filtered_count,
        "platform_settings": PlatformSettings.get_settings(),
    }
    return render(request, "admin/subscriptions.html", context)


# ==============================================================================
#        شاشات الإدارة المنفصلة: المهن / التخصصات / المؤسسات / المحلات
# ==============================================================================
def _toggle_active_obj(request, model_cls, obj_id, label_prefix):
    """مساعد موحد لتبديل حالة التفعيل (is_active) ومسح كاش الإحصائيات."""
    obj = get_object_or_404(model_cls, pk=obj_id)
    obj.is_active = not obj.is_active
    obj.save(update_fields=["is_active"])
    cache.delete("admin_dashboard_metrics")
    state_txt = "تفعيل" if obj.is_active else "تعطيل"
    messages.success(request, f"تم {state_txt} {label_prefix} «{obj.name}» بنجاح.")


@staff_member_required
def admin_professions(request):
    """شاشة إدارة وإحصائيات المهن الحرفية والمهنية."""
    import uuid
    from django.core.paginator import Paginator

    if request.method == "POST":
        action = request.POST.get("action")
        if action == "add_profession":
            name = (request.POST.get("name") or "").strip()
            icon = (request.POST.get("icon") or "").strip()
            category_id = (request.POST.get("category_id") or "").strip()
            is_any_job = request.POST.get("is_any_job") == "on"

            if not name:
                messages.error(request, "يرجى كتابة اسم المهنة.")
            elif Profession.objects.filter(name__iexact=name).exists():
                messages.error(request, f"المهنة «{name}» موجودة بالفعل مسبقاً!")
            else:
                cat = ProfessionCategory.objects.filter(pk=category_id).first() if category_id.isdigit() else None
                prof = Profession.objects.create(
                    name=name,
                    icon=icon,
                    code=f"prof_{uuid.uuid4().hex[:12]}",
                    category=cat,
                    is_any_job=is_any_job,
                    is_active=True,
                )
                cache.delete("admin_dashboard_metrics")
                cache.delete("admin_profession_count_lookups")
                messages.success(request, f"تمت إضافة المهنة «{prof.name}» بنجاح!")
        elif action == "toggle_profession":
            _toggle_active_obj(request, Profession, request.POST.get("profession_id"), "المهنة")
            cache.delete("admin_profession_count_lookups")
        return redirect("admin_professions")

    q = (request.GET.get("q") or "").strip()
    status_filter = request.GET.get("status", "all")
    cat_filter = (request.GET.get("category") or "").strip()

    qs = Profession.objects.select_related("category").annotate(c=Count("primary_workers"))
    if q:
        qs = qs.filter(Q(name__icontains=q) | Q(code__icontains=q))
    if status_filter == "active":
        qs = qs.filter(is_active=True)
    elif status_filter == "inactive":
        qs = qs.filter(is_active=False)
    if cat_filter.isdigit():
        qs = qs.filter(category_id=int(cat_filter))
    qs = qs.order_by("-c", "name")

    aggs = Profession.objects.aggregate(
        total_count=Count("id"),
        active_count=Count("id", filter=Q(is_active=True)),
        inactive_count=Count("id", filter=Q(is_active=False)),
        any_job_count=Count("id", filter=Q(is_any_job=True)),
    )
    total_workers = WorkerProfile.objects.filter(worker_type=WorkerProfile.WorkerType.PROFESSIONAL).count()

    paginator = Paginator(qs, 40)
    page_obj = paginator.get_page(request.GET.get("page"))

    return render(request, "admin/professions.html", {
        "page_obj": page_obj,
        "professions": page_obj.object_list,
        "categories": ProfessionCategory.objects.all().order_by("name"),
        "q": q,
        "status_filter": status_filter,
        "cat_filter": cat_filter,
        "total_count": aggs["total_count"] or 0,
        "active_count": aggs["active_count"] or 0,
        "inactive_count": aggs["inactive_count"] or 0,
        "any_job_count": aggs["any_job_count"] or 0,
        "total_workers": total_workers,
    })


@staff_member_required
def admin_specializations(request):
    """شاشة إدارة وإحصائيات التخصصات الأكاديمية."""
    import uuid
    from django.core.paginator import Paginator
    from ..models import College

    if request.method == "POST":
        action = request.POST.get("action")
        if action == "add_specialization":
            name = (request.POST.get("name") or "").strip()
            icon = (request.POST.get("icon") or "").strip()
            college_id = (request.POST.get("college_id") or "").strip()

            if not name:
                messages.error(request, "يرجى كتابة اسم التخصص الأكاديمي.")
            elif Specialization.objects.filter(name__iexact=name).exists():
                messages.error(request, f"التخصص «{name}» موجود مسبقاً!")
            else:
                college = College.objects.filter(pk=college_id).first() if college_id.isdigit() else None
                spec = Specialization.objects.create(
                    name=name,
                    icon=icon,
                    code=f"spec_{uuid.uuid4().hex[:12]}",
                    college=college,
                    is_active=True,
                )
                cache.delete("admin_dashboard_metrics")
                messages.success(request, f"تمت إضافة التخصص الأكاديمي «{spec.name}» بنجاح!")
        elif action == "toggle_specialization":
            _toggle_active_obj(request, Specialization, request.POST.get("specialization_id"), "التخصص")
        return redirect("admin_specializations")

    q = (request.GET.get("q") or "").strip()
    status_filter = request.GET.get("status", "all")
    college_filter = (request.GET.get("college") or "").strip()

    qs = Specialization.objects.select_related("college").annotate(c=Count("primary_academics"))
    if q:
        qs = qs.filter(Q(name__icontains=q) | Q(code__icontains=q))
    if status_filter == "active":
        qs = qs.filter(is_active=True)
    elif status_filter == "inactive":
        qs = qs.filter(is_active=False)
    if college_filter.isdigit():
        qs = qs.filter(college_id=int(college_filter))
    qs = qs.order_by("-c", "name")

    aggs = Specialization.objects.aggregate(
        total_count=Count("id"),
        active_count=Count("id", filter=Q(is_active=True)),
        inactive_count=Count("id", filter=Q(is_active=False)),
    )
    total_academics = WorkerProfile.objects.filter(worker_type=WorkerProfile.WorkerType.ACADEMIC).count()

    paginator = Paginator(qs, 40)
    page_obj = paginator.get_page(request.GET.get("page"))

    return render(request, "admin/specializations.html", {
        "page_obj": page_obj,
        "specializations": page_obj.object_list,
        "colleges": College.objects.filter(is_active=True).order_by("name"),
        "q": q,
        "status_filter": status_filter,
        "college_filter": college_filter,
        "total_count": aggs["total_count"] or 0,
        "active_count": aggs["active_count"] or 0,
        "inactive_count": aggs["inactive_count"] or 0,
        "total_academics": total_academics,
    })


@staff_member_required
def admin_institutions(request):
    """شاشة إدارة وإحصائيات المؤسسات التعليمية وأنواعها."""
    from django.core.paginator import Paginator

    if request.method == "POST":
        action = request.POST.get("action")
        if action == "add_institution_type":
            name = (request.POST.get("name") or "").strip()
            icon = (request.POST.get("icon") or "").strip()

            if not name:
                messages.error(request, "يرجى كتابة اسم نوع المؤسسة.")
            elif InstitutionType.objects.filter(name__iexact=name).exists():
                messages.error(request, f"نوع المؤسسة «{name}» موجود مسبقاً!")
            else:
                it = InstitutionType.objects.create(name=name, icon=icon, is_active=True)
                cache.delete("admin_dashboard_metrics")
                messages.success(request, f"تمت إضافة نوع المؤسسة «{it.name}» بنجاح!")
        elif action == "toggle_institution_type":
            _toggle_active_obj(request, InstitutionType, request.POST.get("type_id"), "نوع المؤسسة")
        return redirect("admin_institutions")

    tab = request.GET.get("tab", "types")
    q = (request.GET.get("q") or "").strip()
    status_filter = request.GET.get("status", "all")

    types_qs = InstitutionType.objects.annotate(c=Count("institutions"))
    if tab == "types" and q:
        types_qs = types_qs.filter(name__icontains=q)
    if tab == "types":
        if status_filter == "active":
            types_qs = types_qs.filter(is_active=True)
        elif status_filter == "inactive":
            types_qs = types_qs.filter(is_active=False)
    types_qs = types_qs.order_by("-c", "name")

    insts_qs = InstitutionProfile.objects.select_related("user", "institution_type").order_by("-user__date_joined")
    if tab == "list" and q:
        insts_qs = insts_qs.filter(
            Q(institution_name__icontains=q)
            | Q(manager_name__icontains=q)
            | Q(address__icontains=q)
            | Q(user__phone__icontains=q)
        )

    type_aggs = InstitutionType.objects.aggregate(
        total_types=Count("id"),
        active_types=Count("id", filter=Q(is_active=True)),
    )
    inst_aggs = User.objects.filter(role=User.Roles.INSTITUTION).aggregate(
        total_institutions=Count("id"),
        verified_institutions=Count("id", filter=Q(verification_status=User.VerificationStatus.VERIFIED)),
        pending_institutions=Count(
            "id",
            filter=Q(verification_status=User.VerificationStatus.PENDING, profile_completed=True),
        ),
    )

    inst_paginator = Paginator(insts_qs, 30)
    inst_page = inst_paginator.get_page(request.GET.get("page"))

    return render(request, "admin/institutions.html", {
        "tab": tab,
        "q": q,
        "status_filter": status_filter,
        "institution_types": types_qs,
        "inst_page": inst_page,
        "institutions": inst_page.object_list,
        "total_types": type_aggs["total_types"] or 0,
        "active_types": type_aggs["active_types"] or 0,
        "total_institutions": inst_aggs["total_institutions"] or 0,
        "verified_institutions": inst_aggs["verified_institutions"] or 0,
        "pending_institutions": inst_aggs["pending_institutions"] or 0,
    })


@staff_member_required
def admin_shops(request):
    """شاشة إدارة وإحصائيات المحلات والأنشطة التجارية."""
    from django.core.paginator import Paginator
    from ..models import ShopActivityCategory

    if request.method == "POST":
        action = request.POST.get("action")
        if action == "add_shop_activity":
            name = (request.POST.get("name") or "").strip()
            icon = (request.POST.get("icon") or "").strip()
            category_id = (request.POST.get("category_id") or "").strip()
            description = (request.POST.get("description") or "").strip()

            if not name:
                messages.error(request, "يرجى كتابة اسم النشاط التجاري.")
            elif ShopActivity.objects.filter(name__iexact=name).exists():
                messages.error(request, f"النشاط «{name}» موجود مسبقاً!")
            else:
                cat = ShopActivityCategory.objects.filter(pk=category_id).first() if category_id.isdigit() else None
                act = ShopActivity.objects.create(
                    name=name,
                    icon=icon,
                    category=cat,
                    description=description,
                    is_active=True,
                )
                cache.delete("admin_dashboard_metrics")
                messages.success(request, f"تمت إضافة النشاط التجاري «{act.name}» بنجاح!")
        elif action == "toggle_shop_activity":
            _toggle_active_obj(request, ShopActivity, request.POST.get("activity_id"), "النشاط")
        return redirect("admin_shops")

    tab = request.GET.get("tab", "activities")
    q = (request.GET.get("q") or "").strip()
    status_filter = request.GET.get("status", "all")

    acts_qs = ShopActivity.objects.select_related("category").annotate(c=Count("shops"))
    if tab == "activities" and q:
        acts_qs = acts_qs.filter(Q(name__icontains=q) | Q(description__icontains=q))
    if tab == "activities":
        if status_filter == "active":
            acts_qs = acts_qs.filter(is_active=True)
        elif status_filter == "inactive":
            acts_qs = acts_qs.filter(is_active=False)
    acts_qs = acts_qs.order_by("-c", "name")

    shops_qs = ShopProfile.objects.select_related("user", "activity").order_by("-user__date_joined")
    if tab == "list" and q:
        shops_qs = shops_qs.filter(
            Q(shop_name__icontains=q)
            | Q(address__icontains=q)
            | Q(activity_type__icontains=q)
            | Q(user__phone__icontains=q)
        )

    act_aggs = ShopActivity.objects.aggregate(
        total_activities=Count("id"),
        active_activities=Count("id", filter=Q(is_active=True)),
    )
    shop_aggs = User.objects.filter(role=User.Roles.SHOP_OWNER).aggregate(
        total_shops=Count("id"),
        verified_shops=Count("id", filter=Q(verification_status=User.VerificationStatus.VERIFIED)),
        pending_shops=Count(
            "id",
            filter=Q(verification_status=User.VerificationStatus.PENDING, profile_completed=True),
        ),
    )

    shop_paginator = Paginator(shops_qs, 30)
    shop_page = shop_paginator.get_page(request.GET.get("page"))

    return render(request, "admin/shops.html", {
        "tab": tab,
        "q": q,
        "status_filter": status_filter,
        "activities": acts_qs,
        "categories": ShopActivityCategory.objects.all().order_by("name"),
        "shop_page": shop_page,
        "shops": shop_page.object_list,
        "total_activities": act_aggs["total_activities"] or 0,
        "active_activities": act_aggs["active_activities"] or 0,
        "total_shops": shop_aggs["total_shops"] or 0,
        "verified_shops": shop_aggs["verified_shops"] or 0,
        "pending_shops": shop_aggs["pending_shops"] or 0,
    })
