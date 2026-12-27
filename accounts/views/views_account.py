import json
import logging

from django.contrib import messages
from django.contrib.admin.views.decorators import staff_member_required
from django.contrib.auth.decorators import login_required
from django.core.cache import cache
from django.db.models import Q
from django.http import FileResponse, Http404, HttpResponse, HttpResponseForbidden, JsonResponse
from django.shortcuts import get_object_or_404, redirect, render
from django.urls import reverse
from django.utils import timezone
from django.views.decorators.http import require_POST

from ..auth_flow import save_user_progress
from ..decorators import role_required
from ..models import (
    HelpText,
    NotificationRecipient,
    PlatformSettings,
    Profession,
    ProfessionCategory,
    Skill,
    User,
    WebPushDevice,
    WorkerProfile,
)

logger = logging.getLogger("accounts.views")

@login_required
def notifications_list_view(request):
    """شاشة استعراض إشعارات المستخدم والتنبيهات الموجهة من الإدارة والمحلية بين المستخدمين."""
    user = request.user
    status_filter = request.GET.get("filter", "all")

    qs = NotificationRecipient.objects.filter(user=user, is_deleted=False).select_related("notification")

    # زيارة مركز الإشعارات = الاطلاع عليها: تُمسح التنبيهات ويختفي العداد بجانب الجرس.
    NotificationRecipient.objects.filter(user=user, is_read=False, is_deleted=False).update(
        is_read=True, read_at=timezone.now()
    )

    if status_filter == "unread":
        qs = qs.filter(is_read=False)
    elif status_filter == "jobs":
        qs = qs.filter(notification__source__in=["job", "application", "seek"])
    elif status_filter == "admin":
        qs = qs.filter(notification__source="admin")

    notifications = qs.order_by("-created_at")

    unread_count = NotificationRecipient.objects.filter(user=user, is_read=False, is_deleted=False).count()
    total_count = NotificationRecipient.objects.filter(user=user, is_deleted=False).count()
    jobs_count = NotificationRecipient.objects.filter(
        user=user, is_deleted=False, notification__source__in=["job", "application", "seek"]
    ).count()
    admin_count = NotificationRecipient.objects.filter(
        user=user, is_deleted=False, notification__source="admin"
    ).count()

    push_devices_count = WebPushDevice.objects.filter(user=user, is_active=True).count()

    context = {
        "notifications": notifications,
        "status_filter": status_filter,
        "unread_count": unread_count,
        "total_count": total_count,
        "jobs_count": jobs_count,
        "admin_count": admin_count,
        "push_subscribed": push_devices_count > 0,
        "push_devices_count": push_devices_count,
    }
    return render(request, "accounts/notifications.html", context)


@login_required
def mark_all_notifications_read(request):
    """تحديد كافة إشعارات المستخدم كمقروءة دفعة واحدة."""
    if request.method == "POST":
        NotificationRecipient.objects.filter(user=request.user, is_read=False, is_deleted=False).update(
            is_read=True, read_at=timezone.now()
        )
        messages.success(request, "تم تحديد جميع الإشعارات كمقروءة.")
    return redirect("accounts:notifications")


@login_required
@require_POST
def mark_notification_read(request, pk):
    """تحديد إشعار فردي كمقروء وتوجيهه للرابط إن وجد."""
    recipient = get_object_or_404(NotificationRecipient, pk=pk, user=request.user, is_deleted=False)
    recipient.mark_as_read()
    link = recipient.notification.link
    if link:
        return redirect(link)
    return redirect("accounts:notifications")


@login_required
@require_POST
def delete_notification(request, pk):
    """حذف إشعار فردي من حساب المستخدم (سواء محلي بين المستخدمين أو من الإدارة)."""
    recipient = get_object_or_404(NotificationRecipient, pk=pk, user=request.user)
    recipient.soft_delete()

    if request.headers.get("x-requested-with") == "XMLHttpRequest" or "application/json" in request.headers.get("Accept", ""):
        return JsonResponse({"ok": True, "message": "تم حذف الإشعار بنجاح."})

    messages.success(request, "تم حذف الإشعار من حسابك بنجاح.")
    return redirect("accounts:notifications")


@login_required
def delete_all_read_notifications(request):
    """حذف جميع الإشعارات المقروءة دفعة واحدة من حساب المستخدم."""
    if request.method == "POST":
        count = NotificationRecipient.objects.filter(
            user=request.user, is_read=True, is_deleted=False
        ).update(is_deleted=True, deleted_at=timezone.now())
        if count > 0:
            messages.success(request, f"تم حذف {count} من الإشعارات المقروءة بنجاح.")
        else:
            messages.info(request, "لا توجد إشعارات مقروءة لحذفها.")
    return redirect("accounts:notifications")


@login_required
def api_live_notifications(request):
    """واجهة JSON لجلب الإشعارات الجديدة لحظياً لعرضها كتنبيهات داخلية منبثقة ولتحديث العداد."""
    user = request.user
    since_id = request.GET.get("since_id")

    base_qs = NotificationRecipient.objects.filter(
        user=user, is_deleted=False
    ).select_related("notification")

    unread_count = base_qs.filter(is_read=False).count()

    new_items_qs = base_qs.filter(is_read=False)
    if since_id and since_id.isdigit():
        new_items_qs = new_items_qs.filter(pk__gt=int(since_id))

    new_items = []
    for item in new_items_qs.order_by("created_at")[:5]:
        n = item.notification
        new_items.append({
            "id": item.pk,
            "title": n.title,
            "message": n.message,
            "type": n.notification_type,
            "source": n.source,
            "is_system": n.is_system,
            "link": n.link or reverse("accounts:notifications"),
            "time": item.created_at.strftime("%I:%M %p"),
        })

    return JsonResponse({
        "ok": True,
        "unread_count": unread_count,
        "new_notifications": new_items,
    })


@login_required
def api_push_subscribe(request):
    """تسجيل اشتراك المتصفح في إشعارات الويب (Push Notifications)."""
    if request.method != "POST":
        return JsonResponse({"ok": False, "error": "POST required"}, status=405)

    try:
        body = json.loads(request.body or b"{}")
        endpoint = (body.get("endpoint") or "").strip()
        if not endpoint:
            return JsonResponse({"ok": False, "error": "No endpoint"}, status=400)

        keys = body.get("keys") or {}
        p256dh = keys.get("p256dh", "")
        auth = keys.get("auth", "")
        ua = request.META.get("HTTP_USER_AGENT", "")[:250]

        device, created = WebPushDevice.objects.update_or_create(
            endpoint=endpoint,
            defaults={
                "user": request.user,
                "p256dh": p256dh,
                "auth": auth,
                "user_agent": ua,
                "is_active": True,
            },
        )
        return JsonResponse({"ok": True, "created": created})
    except Exception as e:
        return JsonResponse({"ok": False, "error": str(e)}, status=400)


@login_required
def api_push_status(request):
    """واجهة JSON تعيد حالة اشتراك المستخدم في الإشعارات خارج المتصفح."""
    devices = WebPushDevice.objects.filter(user=request.user, is_active=True)
    return JsonResponse({
        "ok": True,
        "subscribed": devices.exists(),
        "devices_count": devices.count(),
    })


@login_required
def api_push_unsubscribe(request):
    """إلغاء الاشتراك: حذف بيانات أجهزة الإشعارات من قاعدة البيانات نهائياً."""
    if request.method != "POST":
        return JsonResponse({"ok": False, "error": "POST required"}, status=405)

    try:
        body = json.loads(request.body or b"{}")
    except (ValueError, TypeError):
        body = {}

    endpoints = body.get("endpoints") or []
    if isinstance(endpoints, str):
        endpoints = [endpoints]
    elif not isinstance(endpoints, (list, tuple)):
        endpoints = []
    if body.get("endpoint"):
        endpoints.append(body["endpoint"])

    devices = WebPushDevice.objects.filter(user=request.user)
    endpoints = [str(item).strip() for item in endpoints if str(item).strip()]
    if endpoints:
        devices = devices.filter(endpoint__in=endpoints)
    deleted, _ = devices.delete()

    return JsonResponse({"ok": True, "deleted": deleted, "reason": "manual"})


def service_worker(request):
    """خدمة ملف Service Worker لدعم إشعارات الويب خارج المتصفح (Web Push)."""
    from django.http import HttpResponse
    content = r"""
const SHELL_CACHE = 'mehnaty-shell-v1';
const STATIC_CACHE = 'mehnaty-static-v1';
const SHELL_KEY = '/?home=1';

self.addEventListener('install', function (event) {
    self.skipWaiting();
    event.waitUntil((async () => {
        try {
            const res = await fetch(SHELL_KEY, { credentials: 'same-origin' });
            if (!res || !res.ok) return;
            const shell = await caches.open(SHELL_CACHE);
            await shell.put(SHELL_KEY, res.clone());
            const html = await res.text();
            const urls = [...new Set(html.match(/\/static\/[^"' <]+/g) || [])];
            const sc = await caches.open(STATIC_CACHE);
            await Promise.all(urls.map((u) => sc.add(u).catch(() => {})));
        } catch (e) {}
    })());
});

self.addEventListener('activate', function (event) {
    event.waitUntil(self.clients.claim());
    event.waitUntil(caches.keys().then((keys) => Promise.all(
        keys.filter((k) => ![SHELL_CACHE, STATIC_CACHE].includes(k)).map((k) => caches.delete(k))
    )));
});

self.addEventListener('fetch', function (event) {
    if (event.request.method !== 'GET') return;
    if (event.request.cache === 'only-if-cached' && event.request.mode !== 'same-origin') return;
    if (event.request.mode === 'navigate') {
        const u = new URL(event.request.url);
        const isHome = u.pathname === '/' && (u.search === '' || u.search === '?home=1');
        if (u.origin === self.location.origin && isHome) {
            event.respondWith(shellFirst(event.request));
            return;
        }
    }
    if (event.request.method === 'GET' && new URL(event.request.url).pathname.startsWith('/static/') && new URL(event.request.url).origin === self.location.origin) {
        event.respondWith(staticFirst(event.request));
        return;
    }
    event.respondWith(fetch(event.request));
});

async function shellFirst(request) {
    const cache = await caches.open(SHELL_CACHE);
    const cached = await cache.match(SHELL_KEY);
    const network = fetch(request).then((res) => {
        if (res && res.ok) cache.put(SHELL_KEY, res.clone());
        return res;
    }).catch(() => null);
    if (!cached) return (await network) || Response.error();
    const timeout = new Promise((resolve) => setTimeout(() => resolve(null), 2500));
    return (await Promise.race([network, timeout])) || cached;
}

async function staticFirst(request) {
    const cache = await caches.open(STATIC_CACHE);
    const hit = await cache.match(request);
    if (hit) return hit;
    const res = await fetch(request).catch(() => null);
    if (res && res.ok) cache.put(request, res.clone());
    return res || Response.error();
}

function readPushPayload(event) {
    var data = {
        title: 'مِهنَتي',
        body: 'لديك إشعار جديد في منصة مِهنَتي',
        url: '/accounts/notifications/',
        icon: '/static/images/icon-192.png',
        badge: '/static/images/badge-96.png',
        tag: ''
    };
    if (!event.data) return data;

    var parsed = null;
    try {
        parsed = event.data.json();
    } catch (e) {
        parsed = null;
    }

    if (parsed && typeof parsed === 'object') {
        data.title = parsed.title || data.title;
        // الخادم يرسل "body"، ونسخ قديمة من الـ SW كانت تقرأ "message" — ندعم الاثنين.
        data.body = parsed.body || parsed.message || data.body;
        data.url = parsed.url || data.url;
        data.icon = parsed.icon || data.icon;
        data.badge = parsed.badge || data.badge;
        data.tag = parsed.tag || '';
    } else {
        try {
            data.body = event.data.text() || data.body;
        } catch (e) {}
    }
    return data;
}

self.addEventListener('push', function (event) {
    var data = readPushPayload(event);
    var options = {
        body: data.body,
        icon: data.icon,
        badge: data.badge,
        dir: 'rtl',
        lang: 'ar',
        vibrate: [200, 100, 200],
        data: { url: data.url },
        tag: data.tag || 'mehnaty-notification',
        renotify: true,
        actions: [
            { action: 'open', title: 'فتح' },
            { action: 'close', title: 'تجاهل' }
        ]
    };
    event.waitUntil(self.registration.showNotification(data.title, options));
});

self.addEventListener('notificationclick', function (event) {
    event.notification.close();
    if (event.action === 'close') return;

    var notificationData = event.notification.data || {};
    var targetUrl = notificationData.url || '/accounts/notifications/';

    event.waitUntil(
        self.clients.matchAll({ type: 'window', includeUncontrolled: true }).then(function (clientList) {
            for (var i = 0; i < clientList.length; i++) {
                var client = clientList[i];
                if ('focus' in client) {
                    client.focus();
                    if ('navigate' in client) return client.navigate(targetUrl);
                    return;
                }
            }
            if (self.clients.openWindow) {
                return self.clients.openWindow(targetUrl);
            }
        })
    );
});
"""
    response = HttpResponse(content.strip(), content_type="application/javascript; charset=utf-8")
    response["Service-Worker-Allowed"] = "/"
    response["Cache-Control"] = "no-cache, no-store, must-revalidate"
    return response


@login_required
def academic_onboarding(request):
    """صفحة اختيار المهن مقسمة حسب الفئات — الخطوة الأولى."""
    if not request.user.is_verified() and not request.user.is_superuser:
        messages.warning(request, "لا يمكن اختيار المهن أو المهارات إلا بعد توثيق حسابك من فريق الدعم.")
        return redirect("accounts:dashboard")
    profile = getattr(request.user, "worker_profile", None)
    if not profile:
        messages.error(request, "هذه الصفحة مخصصة لحسابات  الاشخاص فقط.")
        return redirect("accounts:dashboard")

    if not profile.onboarding_skills_prompt_dismissed:
        profile.onboarding_skills_prompt_dismissed = True
        profile.save(update_fields=["onboarding_skills_prompt_dismissed"])

    if request.GET.get("skip") == "1":
        save_user_progress(
            request.user,
            step=User.AuthProgressStep.COMPLETED,
            url=reverse("accounts:dashboard"),
            onboarding_completed=True,
        )
        return redirect("accounts:dashboard")

    categories = ProfessionCategory.objects.filter(is_active=True).prefetch_related("professions")
    professions = Profession.objects.filter(is_active=True).select_related("category")
    selected_professions = [p.pk for p in (profile.profession, profile.profession_2, profile.profession_3) if p]

    if request.method == "POST":
        ids = list(dict.fromkeys(request.POST.getlist("professions")))[:3]
        active = list(Profession.objects.filter(pk__in=ids, is_active=True))
        by_id = {str(p.pk): p for p in active}
        ordered = [by_id[i] for i in ids if i in by_id]
        profile.profession = ordered[0] if len(ordered) > 0 else None
        profile.profession_2 = ordered[1] if len(ordered) > 1 else None
        profile.profession_3 = ordered[2] if len(ordered) > 2 else None
        profile.save()
        save_user_progress(
            request.user,
            step=User.AuthProgressStep.ACADEMIC_ONBOARDING_SKILLS,
            url=reverse("accounts:academic_onboarding_skills"),
        )
        messages.success(request, "تم حفظ المهن بنجاح! الآن اختر مهاراتك.")
        return redirect("accounts:academic_onboarding_skills")

    save_user_progress(
        request.user,
        step=User.AuthProgressStep.ACADEMIC_ONBOARDING,
        url=request.get_full_path(),
    )

    return render(
        request,
        "accounts/academic_onboarding.html",
        {
            "profile": profile,
            "categories": categories,
            "professions": professions,
            "selected_professions": selected_professions,
        },
    )


@login_required
def academic_onboarding_skills(request):
    """صفحة اختيار المهارات — الخطوة الثانية."""
    if not request.user.is_verified() and not request.user.is_superuser:
        messages.warning(request, "لا تظهر المهارات إلا بعد اعتماد وتوثيق حسابك من فريق الدعم.")
        return redirect("accounts:dashboard")
    from ..models import SkillOption

    profile = getattr(request.user, "worker_profile", None)
    if not profile:
        messages.error(request, "هذه الصفحة مخصصة لحسابات الكوادر والمهنيين فقط.")
        return redirect("accounts:dashboard")

    # ---- 1. جمع تخصصات ومهن العامل ----
    worker_specs = []
    if getattr(profile, "spec_main_id", None) and profile.spec_main:
        worker_specs.append(profile.spec_main)
    if getattr(profile, "spec_second_id", None) and profile.spec_second:
        worker_specs.append(profile.spec_second)

    worker_profs = []
    for p in (getattr(profile, "profession", None),
              getattr(profile, "profession_2", None),
              getattr(profile, "profession_3", None)):
        if p:
            worker_profs.append(p)

    # ---- 2. تجهيز الكيانات (تخصصات ثم مهن) بالترتيب ----
    entities = []
    for spec in worker_specs:
        entities.append({
            "type": "spec",
            "obj": spec,
            "name": spec.name,
            "icon": getattr(spec, "icon", None) or "",
            "skills_qs": Skill.objects.filter(is_active=True, specializations=spec).exclude(code__startswith="opt_"),
        })

    for prof in worker_profs:
        entities.append({
            "type": "profession",
            "obj": prof,
            "name": prof.name,
            "icon": getattr(prof, "icon", None) or "",
            "skills_qs": Skill.objects.filter(is_active=True, professions=prof).exclude(code__startswith="opt_"),
        })

    # ---- 3. المعالجة عند الحفظ (POST) ----
    if request.method == "POST":
        submitted_skill_ids = list(
            Skill.objects.filter(
                pk__in=request.POST.getlist("skills"), is_active=True
            )
            .exclude(display_mode=Skill.DisplayMode.QUESTION)
            .values_list("pk", flat=True)
        )

        option_ids = []
        for key, vals in request.POST.lists():
            if key.startswith("skill_option_"):
                option_ids.extend(vals)

        chosen_options = []
        if option_ids:
            chosen_options = list(
                SkillOption.objects.filter(pk__in=option_ids)
                .select_related("skill")
                .order_by("order", "id")
            )

        # كل خيار مختار لمهارة نوع "سؤال" يُحفظ كمهارة مستقلة باسم (نص المهارة — الخيار)
        # أما مهارة السؤال نفسها فلا تُحفظ في حساب المستخدم أبداً (وإن لم يحدد أي خيار يتم تجاهلها)
        skill_ids = list(submitted_skill_ids)

        for opt in chosen_options:
            skill = opt.sync_separate_skill()
            if skill and skill.pk not in skill_ids:
                skill_ids.append(skill.pk)

        # حفظ إجابات المهارات (نص) للمهارات من نوع سؤال
        answers = {}
        for key, vals in request.POST.lists():
            if key.startswith("skill_option_"):
                sid = key.replace("skill_option_", "")
                labels = list(
                    SkillOption.objects.filter(pk__in=vals).values_list("label", flat=True)
                )
                if labels:
                    answers[sid] = labels
        profile.skill_answers = answers

        profile.skills.set(skill_ids)
        from django.utils import timezone
        profile.skills_last_saved_at = timezone.now()
        profile.onboarding_skills_prompt_dismissed = True
        profile.save(update_fields=["skill_answers", "skills_last_saved_at", "onboarding_skills_prompt_dismissed"])
        messages.success(request, " تم حفظ المهارات بنجاح!")
        action = request.POST.get("action", "save")
        if action == "view_cv":
            target_url = reverse("accounts:profile_detail", username=request.user.username)
        else:
            target_url = reverse("accounts:dashboard")
        save_user_progress(
            request.user,
            step=User.AuthProgressStep.COMPLETED,
            url=target_url,
            onboarding_completed=True,
        )
        return redirect(target_url)

    previous_skills_last_saved_at = profile.skills_last_saved_at
    update_prompt_fields = []
    if not profile.onboarding_skills_prompt_dismissed:
        profile.onboarding_skills_prompt_dismissed = True
        update_prompt_fields.append("onboarding_skills_prompt_dismissed")
    if profile.skills_last_saved_at is not None:
        from django.utils import timezone
        profile.skills_last_saved_at = timezone.now()
        update_prompt_fields.append("skills_last_saved_at")
    if update_prompt_fields:
        profile.save(update_fields=update_prompt_fields)

    save_user_progress(
        request.user,
        step=User.AuthProgressStep.ACADEMIC_ONBOARDING_SKILLS,
        url=request.get_full_path(),
    )

    # ---- 4. بناء تسلسل الشاشات (Screens Sequence) ----
    screens = []
    seen_skill_ids = set()

    def enrich_skills(skills_list):
        for s in skills_list:
            if s.display_mode == "question":
                s.loaded_options = list(s.skill_options.all().order_by("order", "id"))
                s.options_list = [line.strip() for line in s.options.splitlines() if line.strip()] if s.options else []
        return skills_list

    for entity in entities:
        entity_skills = list(
            entity["skills_qs"]
            .prefetch_related("skill_options")
            .order_by("page_index", "name")
        )
        if not entity_skills:
            continue

        main_skills = []
        standalone_skills = []
        extra_pages_skills = {}

        for s in entity_skills:
            if s.pk in seen_skill_ids:
                continue
            if s.display_mode == "standalone":
                standalone_skills.append(s)
            elif s.page_index and s.page_index > 1:
                extra_pages_skills.setdefault(s.page_index, []).append(s)
            else:
                main_skills.append(s)

        # 1. شاشة المهارات الأساسية للتخصص / المهنة
        if main_skills:
            screens.append({
                "entity": entity,
                "title": f"مهارات تخصص: {entity['name']}" if entity["type"] == "spec" else f"مهارات مهنة: {entity['name']}",
                "subtitle": f"حدد المهارات التي تتقنها في مجال {entity['name']}.",
                "badge": f"{entity['icon']} {entity['name']}",
                "screen_type": "standard",
                "skills": enrich_skills(main_skills),
            })
            seen_skill_ids.update(s.pk for s in main_skills)

        # 2. مهارات التخصص المنفصلة (Standalone) إن وُجدت
        for s in standalone_skills:
            screens.append({
                "entity": entity,
                "title": s.name,
                "subtitle": s.question or f"مهارة منفصلة تابعة لـ {entity['name']}.",
                "badge": f"{entity['icon']} {entity['name']}",
                "screen_type": "standalone",
                "standalone_skill": s,
            })
            seen_skill_ids.add(s.pk)

        # 3. مهارات التخصص التي تم تحديدها في شاشات إضافية (page_index > 1)
        for pg_num in sorted(extra_pages_skills.keys()):
            pg_skills = extra_pages_skills[pg_num]
            screens.append({
                "entity": entity,
                "title": f"{entity['name']} — مهارات إضافية",
                "subtitle": f"حدد المهارات الإضافية المرتبطة بـ {entity['name']}.",
                "badge": f"{entity['icon']} {entity['name']}",
                "screen_type": "standard",
                "skills": enrich_skills(pg_skills),
            })
            seen_skill_ids.update(s.pk for s in pg_skills)

    # ترقيم الشاشات
    for idx, scr in enumerate(screens, start=1):
        scr["screen_index"] = idx

    selected_skills = set(profile.skills.values_list("pk", flat=True))
    selected_options = set()
    saved_answers = getattr(profile, "skill_answers", {}) or {}

    # استرجاع الخيارات المحددة سابقاً من المهارات المشتقة (opt_<id>) ومن skill_answers
    for code in profile.skills.filter(code__startswith="opt_").values_list("code", flat=True):
        raw_id = code[4:]
        if raw_id.isdigit():
            selected_options.add(int(raw_id))

    answer_skill_ids = [int(k) for k in saved_answers.keys() if str(k).isdigit() and saved_answers.get(k)]
    if answer_skill_ids:
        for o in SkillOption.objects.filter(skill_id__in=answer_skill_ids):
            labels = saved_answers.get(str(o.skill_id), [])
            if o.label in labels:
                selected_options.add(o.pk)

    return render(
        request,
        "accounts/academic_onboarding_skills.html",
        {
            "profile": profile,
            "selected_skills": selected_skills,
            "selected_options": selected_options,
            "skills_last_saved_at": previous_skills_last_saved_at,
            "screens": screens,
            "total_screens": len(screens),
        },
    )



@staff_member_required
def pending_applicants(request):
    """
    شاشة إدارة وفرز المتقدمين للتوثيق والاعتماد:
    مهنيين، أكاديميين، محلات تجارية، ومؤسسات تعليمية،
    مع استعراض كامل البيانات المرسلة وأزرار القبول والرفض.
    """
    from django.db.models import Q
    from ..models import User

    t = request.GET.get("type", "all").strip().lower()
    if t not in ("professional", "academic", "shop", "institution"):
        t = "all"

    status_filter = request.GET.get("status", "pending").strip().lower()
    if status_filter not in ("pending", "verified", "rejected"):
        status_filter = "all" if status_filter == "all" else "pending"

    profile_filter = request.GET.get("profile", "all").strip().lower()
    if profile_filter not in ("completed", "incomplete"):
        profile_filter = "all"

    q_search = request.GET.get("q", "").strip()

    # القاعدة الأساسية للمستخدمين العاديين (استبعاد حسابات الإدارة)
    base_all = User.objects.exclude(is_staff=True, is_superuser=True)

    # فلترة الحالة
    if status_filter == "pending":
        scoped = base_all.filter(
            verification_status=User.VerificationStatus.PENDING,
            profile_completed=True,
        )
    elif status_filter == "verified":
        scoped = base_all.filter(verification_status=User.VerificationStatus.VERIFIED)
    elif status_filter == "rejected":
        scoped = base_all.filter(verification_status=User.VerificationStatus.REJECTED)
    else:
        scoped = base_all

    # إحصائيات الحالة الشاملة
    status_counts = {
        "pending": base_all.filter(
            verification_status=User.VerificationStatus.PENDING,
            profile_completed=True,
        ).count(),
        "verified": base_all.filter(verification_status=User.VerificationStatus.VERIFIED).count(),
        "rejected": base_all.filter(verification_status=User.VerificationStatus.REJECTED).count(),
        "all": base_all.count(),
    }

    # إحصائيات الفئات حسب نطاق الحالة المحدد
    counts = {
        "all": scoped.count(),
        "professional": scoped.filter(role=User.Roles.WORKER, worker_profile__worker_type="professional").count(),
        "academic": scoped.filter(role=User.Roles.WORKER, worker_profile__worker_type="academic").count(),
        "shop": scoped.filter(role=User.Roles.SHOP_OWNER).count(),
        "institution": scoped.filter(role=User.Roles.INSTITUTION).count(),
    }

    # إحصائيات رفع البيانات ضمن الحالة المحددة
    profile_counts = {
        "completed": scoped.filter(profile_completed=True).count(),
        "incomplete": scoped.filter(profile_completed=False).count(),
    }

    # فلترة الفئة المحددة
    qs = scoped
    if profile_filter == "completed":
        qs = qs.filter(profile_completed=True)
    elif profile_filter == "incomplete":
        qs = qs.filter(profile_completed=False)
    if t == "professional":
        qs = qs.filter(role=User.Roles.WORKER, worker_profile__worker_type="professional")
    elif t == "academic":
        qs = qs.filter(role=User.Roles.WORKER, worker_profile__worker_type="academic")
    elif t == "shop":
        qs = qs.filter(role=User.Roles.SHOP_OWNER)
    elif t == "institution":
        qs = qs.filter(role=User.Roles.INSTITUTION)

    # البحث بالاسم أو الهاتف أو المدينة أو المهنة أو النشاط
    if q_search:
        qs = qs.filter(
            Q(username__icontains=q_search)
            | Q(full_name__icontains=q_search)
            | Q(phone__icontains=q_search)
            | Q(whatsapp__icontains=q_search)
            | Q(email__icontains=q_search)
            | Q(city__icontains=q_search)
            | Q(worker_profile__profession__name__icontains=q_search)
            | Q(worker_profile__spec_main__name__icontains=q_search)
            | Q(shop_profile__shop_name__icontains=q_search)
            | Q(shop_profile__activity__name__icontains=q_search)
            | Q(institution_profile__institution_name__icontains=q_search)
            | Q(institution_profile__institution_type__name__icontains=q_search)
        )

    users = qs.select_related(
        "worker_profile",
        "worker_profile__profession",
        "worker_profile__profession_2",
        "worker_profile__profession_3",
        "worker_profile__spec_main",
        "worker_profile__spec_main__college",
        "worker_profile__spec_second",
        "shop_profile",
        "shop_profile__activity",
        "institution_profile",
        "institution_profile__institution_type",
    ).prefetch_related("worker_profile__skills").order_by("-date_joined")

    return render(
        request,
        "accounts/pending_applicants.html",
        {
            "users": users,
            "type": t,
            "status": status_filter,
            "profile_filter": profile_filter,
            "q": q_search,
            "counts": counts,
            "status_counts": status_counts,
            "profile_counts": profile_counts,
        },
    )


@staff_member_required
def review_applicant(request, pk):
    """
    اعتماد أو رفض/إرجاع المتقدم مع إمكانية التحديث المباشر عبر AJAX.
    """
    from django.http import FileResponse, Http404, HttpResponse, HttpResponseForbidden, JsonResponse
    user = get_object_or_404(User, pk=pk)

    if request.method == "POST":
        action = request.POST.get("action")
        if action in ("approve", "accept"):
            user.mark_verified()
            msg = f"تم اعتماد وتوثيق حساب {user.display_name} بنجاح وتفعيل باقته المجانية."
            status_val = "verified"
            status_label = "موثّق ومعتمد"
        elif action == "reject":
            reason = request.POST.get("reason", "").strip() or request.POST.get("rejection_reason", "").strip()
            issue = request.POST.get("issue", "").strip() or request.POST.get("issue_field", "").strip()
            user.verification_status = User.VerificationStatus.REJECTED
            user.verification_rejection_reason = reason
            user.verification_issue_field = issue
            user.save(update_fields=[
                "verification_status",
                "verification_rejection_reason",
                "verification_issue_field",
            ])
            msg = f"تم إرجاع حساب {user.display_name} لتصحيح البيانات."
            status_val = "rejected"
            status_label = "يحتاج تصحيح بيانات"
        else:
            msg = "إجراء غير معروف."
            status_val = user.verification_status
            status_label = user.get_verification_status_display()

        if request.headers.get("x-requested-with") == "XMLHttpRequest" or request.GET.get("format") == "json":
            return JsonResponse({
                "success": True,
                "status": status_val,
                "status_label": status_label,
                "message": msg,
            })

        messages.success(request, msg)

    referer = request.META.get("HTTP_REFERER")
    if referer and "pending-applicants" in referer:
        return redirect(referer)
    return redirect("accounts:pending_applicants")

def help_page(request):
    texts = HelpText.objects.filter(is_active=True)
    return render(request, "accounts/help.html", {"texts": texts})


def terms_page(request):
    """صفحة الشروط والأحكام — متاحة للجميع دون تسجيل دخول."""
    return render(request, "accounts/terms.html")


def privacy_page(request):
    """صفحة سياسة الخصوصية — متاحة للجميع دون تسجيل دخول."""
    return render(request, "accounts/privacy.html")


@login_required
@role_required("worker")
def upload_cv(request):
    """رفع أو استبدال السيرة الذاتية — متاح دائماً لحسابات المهنيين والأكاديميين."""
    profile = getattr(request.user, "worker_profile", None)
    if not profile:
        messages.error(request, "هذه الصفحة مخصصة لحسابات المهنيين والأكاديميين فقط.")
        return redirect("accounts:dashboard")

    if request.method == "POST":
        cv = request.FILES.get("cv_file")
        if cv:
            # التحقق من نوع الملف
            allowed_types = ["application/pdf", "application/msword",
                             "application/vnd.openxmlformats-officedocument.wordprocessingml.document"]
            allowed_extensions = [".pdf", ".doc", ".docx"]
            import os
            ext = os.path.splitext(cv.name)[1].lower()
            if ext not in allowed_extensions:
                messages.error(request, "نوع الملف غير مدعوم — يُرجى رفع ملف PDF أو Word فقط.")
                return redirect("accounts:upload_cv")
            if cv.size > 5 * 1024 * 1024:  # 5MB
                messages.error(request, "حجم الملف كبير جداً — الحد الأقصى 5 ميغابايت.")
                return redirect("accounts:upload_cv")
            # حذف السيرة القديمة قبل الرفع
            if profile.cv_file:
                try:
                    import os as _os
                    if _os.path.isfile(profile.cv_file.path):
                        _os.remove(profile.cv_file.path)
                except Exception:
                    pass
            profile.cv_file = cv
            profile.save(update_fields=["cv_file"])
            messages.success(request, " تم رفع سيرتك الذاتية بنجاح! ستظهر لأصحاب العمل عند مراجعة ملفك.")
        else:
            messages.error(request, "لم يتم اختيار ملف — يُرجى اختيار ملف السيرة الذاتية.")
        return redirect("accounts:profile_detail", username=request.user.username)

    return render(request, "accounts/upload_cv.html", {
        "profile": profile,
        "has_cv": bool(profile.cv_file),
    })


@login_required
def worker_cv_download(request, user_id):
    """نقطة وصول محمية للسيرة الذاتية — تتحقق من الصلاحية والتوثيق والاشتراك والحصة وحد المعدل."""
    user = request.user
    is_admin = user.is_superuser or user.is_staff
    is_owner = user.pk == user_id
    if not (is_admin or is_owner or user.is_employer()):
        return HttpResponseForbidden(
            "غير مصرح لك بفتح السيرة الذاتية — متاح فقط لأصحاب المحلات والمؤسسات."
        )
    from ..models import WorkerProfile

    wp = get_object_or_404(WorkerProfile.objects.select_related("user"), user_id=user_id)
    target_user = wp.user

    if not is_admin and not is_owner:
        rate_key = f"cv_dl_rate:{user.pk}"
        rate_count = cache.get(rate_key, 0)
        if rate_count >= 20:
            return HttpResponse(
                "تم تجاوز الحد المسموح لتنزيل السير الذاتية، يرجى المحاولة لاحقاً.",
                status=429,
            )
        if user.requires_complete_profile_for_action("profile_open", target_user):
            return HttpResponseForbidden(
                "لقد وصلت إلى الحد المسموح لفتح الملفات — يرجى إكمال بياناتك وتوثيق حسابك للمتابعة."
            )
        if not user.has_full_directory_access():
            return HttpResponseForbidden(
                "تنزيل السيرة الذاتية متاح للمشتركين فقط — يرجى الاشتراك في إحدى الباقات."
            )

    if not wp.cv_file:
        raise Http404("لا توجد سيرة ذاتية مرفوعة.")

    if not is_admin and not is_owner:
        unlocked_ids = list(request.session.get("unlocked_worker_ids", []))
        already_unlocked = (
            PlatformSettings.get_settings().is_free_mode_active
            or user.has_unlocked_worker(target_user)
            or target_user.pk in unlocked_ids
        )
        if request.method == "POST":
            if not already_unlocked:
                if not user.unlock_worker(target_user):
                    return HttpResponseForbidden(
                        "لقد استنفدت رصيد فتح الملفات — يرجى ترقية باقتك لفتح المزيد من الملفات."
                    )
                unlocked_ids.append(target_user.pk)
                request.session["unlocked_worker_ids"] = unlocked_ids
            user.record_opened_profile(target_user)
        elif not already_unlocked:
            return HttpResponseForbidden(
                "يجب الضغط على «اعرض بيانات التواصل» أولاً لفتح السيرة الذاتية."
            )
        if not cache.add(rate_key, 1, timeout=3600):
            try:
                cache.incr(rate_key)
            except ValueError:
                cache.set(rate_key, rate_count + 1, timeout=3600)

    storage = wp.cv_file.storage
    if hasattr(storage, "bucket"):
        try:
            signed_url = storage.url(wp.cv_file.name, expire=300)
            return redirect(signed_url)
        except TypeError:
            return redirect(wp.cv_file.url)
    import mimetypes

    content_type = mimetypes.guess_type(wp.cv_file.name)[0] or "application/pdf"
    return FileResponse(wp.cv_file.open("rb"), content_type=content_type)


@login_required
def settings_view(request):
    """شاشة الإعدادات الموحدة (الحساب، التطبيق، الأمان)."""
    devices_count = WebPushDevice.objects.filter(user=request.user, is_active=True).count()
    return render(
        request,
        "accounts/settings.html",
        {
            "push_subscribed": devices_count > 0,
            "push_devices_count": devices_count,
        },
    )
