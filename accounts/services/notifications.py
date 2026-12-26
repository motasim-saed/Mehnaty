import logging
import sys
import threading
from django.conf import settings
from django.db import close_old_connections
from django.urls import reverse
from django.utils import timezone
from accounts.models import Notification, NotificationRecipient, User, WorkerProfile

logger = logging.getLogger(__name__)


def _run_in_background_if_live(fn, *args, **kwargs):
    """تشغيل الإشعارات الجماعية في خيط خلفي حتى لا يتأخر رد الطلب أو يصل للتايم آوت مع الأعداد الكبيرة."""
    from django.core import mail

    if getattr(settings, "TESTING", False) or "test" in sys.argv or hasattr(mail, "outbox"):
        return fn(*args, **kwargs)

    def _runner():
        close_old_connections()
        try:
            fn(*args, **kwargs)
        except Exception as exc:
            logger.error(f"[Notification Engine] خطأ في الخيط الخلفي: {exc}")
        finally:
            close_old_connections()

    t = threading.Thread(target=_runner, daemon=True)
    t.start()
    return True


def create_user_notification(
    user,
    title: str,
    message: str,
    notification_type: str = Notification.NotificationType.INFO,
    link: str = "",
    source: str = Notification.Source.JOB,
    is_system: bool = False,
):
    """إنشاء إشعار موجه لمستخدم محدد وحفظه في سجلاته."""
    if not user or not user.is_active:
        return None

    try:
        notif = Notification.objects.create(
            title=title,
            message=message,
            notification_type=notification_type,
            target_group=Notification.TargetGroup.SPECIFIC,
            link=link or "",
            source=source,
            is_system=is_system,
        )
        recipient = NotificationRecipient.objects.create(
            notification=notif,
            user=user,
            is_read=False,
            is_deleted=False,
        )
        # ── إرسال Web Push حقيقي للمستخدم (يصل حتى لو المتصفح مغلق) ──
        try:
            from accounts.services.push_sender import send_web_push
            send_web_push(user, title=title, body=message, url=link or "/")
        except Exception as push_err:
            logger.warning(f"[WebPush] فشل إرسال Push للمستخدم {user.pk}: {push_err}")
        return recipient
    except Exception as e:
        logger.error(f"[Notification Engine] فشل إنشاء الإشعار للمستخدم {user.pk}: {e}")
        return None


def notify_matching_workers_for_job(job):
    """
    إشعار جميع العمال والأكاديميين المطابقين للوظيفة المنشورة فوراً (بدون حد):
    - يتم الفحص أولاً بدقة حسب المهنة أو التخصص أو المهارات المرتبطة بالوظيفة الفرعية.
    - إذا كان للعامل صلاحية الوصول: يظهر له رابط الوظيفة للتصفح والتقديم.
    - إذا كان محجوباً بسبب حد التوثيق أو غير مشترك في الوضع المدفوع: يصل العنوان فقط بدون أي تفاصيل.
    """
    if not job or job.status != "open":
        return 0

    try:
        from jobs.services import job_match_for_worker

        workers_qs = (
            User.objects.filter(role=User.Roles.WORKER, is_active=True)
            .exclude(verification_status=User.VerificationStatus.REJECTED)
            .exclude(pk=job.shop_owner_id)
            .select_related(
                "worker_profile",
                "worker_profile__profession",
                "worker_profile__profession_2",
                "worker_profile__profession_3",
                "worker_profile__spec_main",
                "worker_profile__spec_second",
            )
            .prefetch_related("worker_profile__skills")
        )

        job_url = reverse("jobs:job_detail", kwargs={"pk": job.pk})
        plans_url = reverse("jobs:subscription_plans")
        complete_profile_url = reverse("accounts:complete_profile")
        dashboard_url = reverse("accounts:dashboard")

        notifications_created = 0
        for worker in workers_qs.iterator(chunk_size=200):
            profile = getattr(worker, "worker_profile", None)
            if profile is None:
                continue

            # الفحص المسبق الدقيق حسب المهنة / التخصص / المهارات المرتبطة بالوظيفة الفرعية
            _, is_match, _ = job_match_for_worker(job, profile, getattr(worker, "city", "") or "")
            if not is_match:
                continue

            is_blocked = worker.is_blocked_by_verification_limit("job_open", job)
            has_access = False
            if not is_blocked:
                try:
                    has_access = worker.has_job_application_quota()
                except Exception:
                    has_access = False

            title = f"💼 فرصة عمل جديدة: {job.title}"

            if has_access:
                message = f"هناك وظيفة جديدة تناسب تخصصك: «{job.title}». قم بالتصفح والتقديم الآن!"
                link = job_url
            elif is_blocked:
                message = f"هناك وظيفة جديدة تناسب تخصصك: «{job.title}». يرجى إكمال بياناتك وتوثيق حسابك للاطلاع على التفاصيل والتقديم!"
                link = complete_profile_url if not worker.profile_completed else dashboard_url
            else:
                message = f"هناك وظيفة جديدة تناسب تخصصك: «{job.title}». جددالاشتراك في باقات مِهنَتي للاطلاع عليها والتقديم!"
                link = plans_url

            create_user_notification(
                user=worker,
                title=title,
                message=message,
                notification_type=Notification.NotificationType.INFO,
                link=link,
                source=Notification.Source.JOB,
                is_system=False,
            )
            notifications_created += 1

        logger.info(f"[Notification Engine] تم إرسال {notifications_created} إشعار مطابقة للوظيفة #{job.pk}")
        return notifications_created
    except Exception as e:
        logger.error(f"[Notification Engine] خطأ أثناء إشعار العمال بالوظيفة #{getattr(job, 'pk', None)}: {e}")
        return 0


def notify_matching_workers_for_job_async(job_id):
    """إطلاق إشعارات الوظيفة المنشورة في الخلفية بدون حظر طلب النشر."""
    def _task():
        from jobs.models import Job
        job = Job.objects.select_related(
            "activity", "activity_role", "profession_required", "shop_owner"
        ).filter(pk=job_id).first()
        if job:
            notify_matching_workers_for_job(job)

    return _run_in_background_if_live(_task)


def notify_employer_new_applicant(application):
    """إشعار صاحب العمل (محل أو مؤسسة) بوجود متقدم جديد لوظيفته."""
    if not application:
        return None

    try:
        job = application.job
        employer = job.shop_owner
        worker_name = application.worker.display_name or "أحد الكوادر"

        title = "📥 متقدم جديد على وظيفتك!"
        message = f"قام «{worker_name}» بالتقديم على وظيفتك: «{job.title}». اضغط لمعاينة طلبه وبياناته والرد عليه."
        link = reverse("jobs:received_applications", kwargs={"pk": job.pk})

        return create_user_notification(
            user=employer,
            title=title,
            message=message,
            notification_type=Notification.NotificationType.SUCCESS,
            link=link,
            source=Notification.Source.APPLICATION,
            is_system=False,
        )
    except Exception as e:
        logger.error(f"[Notification Engine] خطأ أثناء إشعار صاحب العمل بالمتقدم: {e}")
        return None


def notify_worker_application_decision(application, decision):
    """إشعار العامل بنتيجة طلبه: قبول أو اعتذار (رفض)."""
    if not application:
        return None

    try:
        worker = application.worker
        job_title = application.job.title
        employer_name = getattr(application.job, "employer_name", "") or application.job.shop_owner.display_name

        if decision == "accept":
            title = "🎉 مبروك! تم قبول طلبك في الوظيفة"
            message = f"يسرنا إبلاغك بأنه تم قبول طلبك لوظيفة «{job_title}» من قِبل {employer_name}. تواصل مع صاحب العمل لمباشرة العمل!"
            notif_type = Notification.NotificationType.SUCCESS
        else:
            title = "ℹ️ تحديث بشأن طلبك للوظيفة"
            message = f"نعتذر منك، لم يتم اختيارك لوظيفة «{job_title}». نتمنى لك التوفيق والقبول في الفرص القادمة!"
            notif_type = Notification.NotificationType.INFO

        link = reverse("jobs:my_applications")

        return create_user_notification(
            user=worker,
            title=title,
            message=message,
            notification_type=notif_type,
            link=link,
            source=Notification.Source.APPLICATION,
            is_system=False,
        )
    except Exception as e:
        logger.error(f"[Notification Engine] خطأ أثناء إشعار العامل بقرار التقديم: {e}")
        return None


def notify_matching_employers_for_seek_request(seek_request, skip_user_ids=None):
    """إشعار جميع أصحاب الأعمال (محلات ومؤسسات) المطابقين للطلب المباشر بدون حد:
    - الفحص المسبق للباحث وأدوار الجهة حسب المهنة/التخصص/المهارات المرتبطة بالوظيفة الفرعية.
    - إخفاء التفاصيل عن غير المشتركين أو المحجوبين بحد التوثيق (العنوان فقط).
    """
    if not seek_request:
        return 0

    try:
        from jobs.services import role_track, seek_match_for_employer, worker_matches_role

        # فحص مسبق أن الباحث يطابق الوظيفة الفرعية بالمهنة أو التخصص أو المهارات
        if seek_request.activity_role is not None:
            seeker_profile = getattr(seek_request.user, "worker_profile", None)
            req_track = getattr(seek_request, "seek_track", None) or role_track(seek_request.activity_role)
            if seeker_profile is None or not worker_matches_role(seeker_profile, seek_request.activity_role, req_track):
                return 0

        employers = (
            User.objects.filter(
                role__in=[User.Roles.SHOP_OWNER, User.Roles.INSTITUTION],
                is_active=True,
            )
            .exclude(verification_status=User.VerificationStatus.REJECTED)
            .exclude(pk=seek_request.user_id)
            .select_related("shop_profile", "institution_profile")
        )

        role_name = (
            seek_request.activity_role.name
            if seek_request.activity_role
            else getattr(seek_request.activity, "name", "مجالك")
        )

        seeker_name = seek_request.user.display_name or "كادر مهني"
        city_str = f" في {seek_request.city}" if seek_request.city else ""

        inbox_url = reverse("jobs:seek_inbox")
        plans_url = reverse("jobs:subscription_plans")
        complete_profile_url = reverse("accounts:complete_profile")
        dashboard_url = reverse("accounts:dashboard")

        count = 0
        for employer in employers.iterator(chunk_size=200):
            score, is_match, _ = seek_match_for_employer(seek_request, employer)
            if not is_match:
                continue
            if skip_user_ids is not None and employer.pk in skip_user_ids:
                continue

            is_blocked = employer.is_blocked_by_verification_limit("profile_open")
            has_access = False
            if not is_blocked:
                try:
                    has_access = employer.has_full_directory_access()
                except Exception:
                    has_access = False

            if has_access:
                title = "🎯 طلب توظيف مباشر في مجالك!"
                message = f"كادر متاح الآن ({seeker_name}) يبحث عن عمل في تخصص «{role_name}»{city_str}. اضغط للمعاينة والتواصل المباشر معه."
                link = inbox_url
            elif is_blocked:
                title = f"🎯 كادر متاح في تخصص «{role_name}»"
                message = f"يتوفر كادر جديد يبحث عن عمل في تخصص «{role_name}». يرجى إكمال بياناتك وتوثيق حسابك للاطلاع على التفاصيل والتواصل."
                link = complete_profile_url if not employer.profile_completed else dashboard_url
            else:
                title = f"🎯 كادر متاح في تخصص «{role_name}»"
                message = f"يتوفر كادر جديد يبحث عن عمل في تخصص «{role_name}». قم بالاشتراك في باقات مِهنَتي للاطلاع على التفاصيل والتواصل."
                link = plans_url

            create_user_notification(
                user=employer,
                title=title,
                message=message,
                notification_type=Notification.NotificationType.INFO,
                link=link,
                source=Notification.Source.SEEK,
                is_system=False,
            )
            if skip_user_ids is not None:
                skip_user_ids.add(employer.pk)
            count += 1
        return count
    except Exception as e:
        logger.error(f"[Notification Engine] خطأ في إشعار أصحاب العمل بطلب الباحث #{getattr(seek_request, 'pk', None)}: {e}")
        return 0


def notify_matching_employers_for_seek_requests_async(seek_request_ids):
    """إشعار أصحاب الأعمال لجميع صفوف الطلب المباشر المنشأة دفعة واحدة في الخلفية."""
    ids = [int(i) for i in (seek_request_ids or []) if i]
    if not ids:
        return 0

    def _task():
        from jobs.models import DirectJobSeekRequest
        reqs = list(
            DirectJobSeekRequest.objects.filter(pk__in=ids)
            .select_related(
                "user", "user__worker_profile",
                "activity", "activity_role",
                "target_shop", "target_institution", "target_institution_type",
            )
            .order_by("id")
        )
        total = 0
        seen_employers = set()
        for req in reqs:
            total += notify_matching_employers_for_seek_request(req, skip_user_ids=seen_employers)
        return total

    return _run_in_background_if_live(_task)


def notify_worker_seek_decision(seek_request, decision, employer):
    """إشعار الباحث عند تفاعل صاحب العمل مع طلبه المباشر (تواصل أو توظيف)."""
    if not seek_request:
        return None

    try:
        worker = seek_request.user
        emp_name = employer.display_name if employer else "صاحب عمل"
        role_name = seek_request.activity_role.name if seek_request.activity_role else "طلبك"

        if decision == "hire":
            title = "🎉 تم اختيارك للتوظيف المباشر!"
            message = f"مبروك! قام «{emp_name}» باختيارك للتوظيف بخصوص طلبك في «{role_name}»."
            notif_type = Notification.NotificationType.SUCCESS
        else:
            title = "📞 تواصل جديد بخصوص طلبك للعمل"
            message = f"قام «{emp_name}» بفتح التواصل معك بخصوص طلبك في «{role_name}». تفقد هاتفك أو محادثاتك."
            notif_type = Notification.NotificationType.INFO

        link = reverse("jobs:my_seek_requests")

        return create_user_notification(
            user=worker,
            title=title,
            message=message,
            notification_type=notif_type,
            link=link,
            source=Notification.Source.SEEK,
            is_system=False,
        )
    except Exception as e:
        logger.error(f"[Notification Engine] خطأ في إشعار العامل بتفاعل صاحب العمل مع الطلب المباشر: {e}")
        return None
