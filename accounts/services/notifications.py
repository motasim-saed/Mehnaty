import logging
from django.urls import reverse
from django.utils import timezone
from accounts.models import Notification, NotificationRecipient, User, WorkerProfile

logger = logging.getLogger(__name__)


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
    إشعار العمال والأكاديميين المطابقين للوظيفة المنشورة فوراً:
    - إذا كان العامل مشتركاً: يظهر له زر 'قم بالتصفح' مع رابط الوظيفة.
    - إذا كان غير مشترك: يظهر له 'قم بالاشتراك للاطلاع عليها' مع رابط باقات الاشتراك.
    """
    if not job or job.status != "open":
        return 0

    try:
        workers_qs = User.objects.filter(role=User.Roles.WORKER, is_active=True).select_related("worker_profile")

        # 1. تصفية حسب المسار (أكاديمي أم مهني)
        if job.target_worker == "academic":
            workers_qs = workers_qs.filter(worker_profile__worker_type=WorkerProfile.WorkerType.ACADEMIC)
        elif job.target_worker == "professional":
            workers_qs = workers_qs.filter(worker_profile__worker_type=WorkerProfile.WorkerType.PROFESSIONAL)

        # 2. تصفية حسب المهنة المطلوبة إذا حُددت
        if job.profession_required_id:
            workers_qs = workers_qs.filter(
                worker_profile__professions__id=job.profession_required_id
            )

        # استبعاد صاحب العمل إذا كان له حساب عامل
        workers_qs = workers_qs.exclude(pk=job.shop_owner_id).distinct()

        # تجنب إرسال إشعارات جماعية ضخمة دفعة واحدة
        matched_workers = list(workers_qs[:200])
        if not matched_workers:
            return 0

        job_url = reverse("jobs:job_detail", kwargs={"pk": job.pk})
        plans_url = reverse("jobs:subscription_plans")

        notifications_created = 0
        for worker in matched_workers:
            # فحص حالة الاشتراك وصلاحية فتح الملفات والتقديم
            has_active_sub = False
            can_open_files = False
            try:
                has_active_sub = (
                    worker.get_active_subscription() is not None
                    or (
                        worker.is_subscribed
                        and (
                            not worker.subscription_expires_at
                            or worker.subscription_expires_at >= timezone.now()
                        )
                    )
                )
                # صلاحية فتح الملفات والتقديم على الوظيفة
                can_open_files = worker.has_job_application_quota()
            except Exception:
                has_active_sub = False
                can_open_files = False

            title = f"💼 فرصة عمل جديدة: {job.title}"

            if has_active_sub and can_open_files:
                # 1. مشترك ولديه صلاحية فتح الملفات والتقديم
                message = f"هناك وظيفة جديدة تناسب تخصصك: «{job.title}». قم بالتصفح والتقديم الآن!"
                link = job_url
            elif has_active_sub and not can_open_files:
                # 2. مشترك ولكن ليس لديه رصيد لفتح الملفات/التقديم (استنفد الرصيد)
                message = f"هناك وظيفة جديدة تناسب تخصصك: «{job.title}». لقد استنفدت رصيدك لفتح الملفات، قم بترقية أو تجديد باقتك للاطلاع عليها والتقديم!"
                link = plans_url
            else:
                # 3. غير مشترك إطلاقاً
                message = f"هناك وظيفة جديدة تناسب تخصصك: «{job.title}». قم بالاشتراك في باقات مِهنَتي للاطلاع عليها والتقديم!"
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


def notify_matching_employers_for_seek_request(seek_request):
    """إشعار أصحاب الأعمال عند نشر طلب توظيف مباشر يطابق نشاطهم أو وظيفتهم الفرعية."""
    if not seek_request:
        return 0

    try:
        from jobs.services import get_seek_inbox_for_employer

        # استهداف أصحاب المحلات والمؤسسات الموثقين
        employers = User.objects.filter(
            role__in=[User.Roles.SHOP_OWNER, User.Roles.INSTITUTION],
            is_active=True,
        ).exclude(pk=seek_request.user_id)

        role_name = (
            seek_request.activity_role.name
            if seek_request.activity_role
            else getattr(seek_request.activity, "name", "مجالك")
        )

        seeker_name = seek_request.user.display_name or "كادر مهني"
        city_str = f" في {seek_request.city}" if seek_request.city else ""

        title = "🎯 طلب توظيف مباشر في مجالك!"
        message = f"كادر متاح الآن ({seeker_name}) يبحث عن عمل في تخصص «{role_name}»{city_str}. اضغط للمعاينة والتواصل المباشر معه."
        link = reverse("jobs:seek_inbox")

        count = 0
        for employer in employers[:50]:
            # التحقق هل الطلب يلائم هذا الصاحب عمل
            inbox_items = get_seek_inbox_for_employer(employer)
            matching_ids = {item["request"].pk for item in inbox_items}
            if seek_request.pk in matching_ids:
                create_user_notification(
                    user=employer,
                    title=title,
                    message=message,
                    notification_type=Notification.NotificationType.INFO,
                    link=link,
                    source=Notification.Source.SEEK,
                    is_system=False,
                )
                count += 1
        return count
    except Exception as e:
        logger.error(f"[Notification Engine] خطأ في إشعار أصحاب العمل بطلب الباحث #{getattr(seek_request, 'pk', None)}: {e}")
        return 0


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
