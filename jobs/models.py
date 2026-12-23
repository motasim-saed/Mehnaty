from datetime import timedelta

from django.conf import settings
from django.db import models
from django.utils import timezone


class Job(models.Model):
    """طلب وظيفة ينشره صاحب المحل أو المؤسسة التعليمية — يراه العمال والمتعلمون"""

    class Status(models.TextChoices):
        OPEN = "open", "مفتوح"
        SUSPENDED = "suspended", "معلق (اكتملت الطلبات)"
        IN_PROGRESS = "in_progress", "قيد التنفيذ"
        DONE = "done", "مكتمل / تم منح الوظيفة"
        CLOSED = "closed", "مغلق"
        EXPIRED = "expired", "منتهية"

    class TargetWorker(models.TextChoices):
        ALL = "all", "الجميع (مهنيين وأكاديميين)"
        PROFESSIONAL = "professional", "المهنيون"
        ACADEMIC = "academic", "الأكاديميون"

    shop_owner = models.ForeignKey(
        settings.AUTH_USER_MODEL, on_delete=models.CASCADE, related_name="posted_jobs", verbose_name="صاحب العمل"
    )
    title = models.CharField(max_length=200, verbose_name="عنوان الوظيفة")
    activity = models.ForeignKey(
        "accounts.ShopActivity",
        on_delete=models.SET_NULL,
        null=True,
        blank=True,
        related_name="jobs",
        verbose_name="نوع النشاط التجاري",
    )
    activity_role = models.ForeignKey(
        "accounts.ActivityRole",
        on_delete=models.SET_NULL,
        null=True,
        blank=True,
        related_name="jobs",
        verbose_name="الوظيفة الفرعية المطلوبة",
    )
    profession_required = models.ForeignKey(
        "accounts.Profession",
        on_delete=models.SET_NULL,
        null=True,
        blank=True,
        related_name="jobs",
        verbose_name="المهنة المطلوبة (للحرفيين)",
    )
    target_worker = models.CharField(
        max_length=20,
        choices=TargetWorker.choices,
        default=TargetWorker.ALL,
        verbose_name="الفئة المستهدفة",
    )
    description = models.TextField(verbose_name="وصف العمل والمهام المطلوبة")
    city = models.CharField(max_length=100, blank=True, verbose_name="المدينة / المحافظة")
    district = models.CharField(max_length=100, blank=True, verbose_name="المديرية / المنطقة")
    # الدوام: فترة واحدة افتراضياً (من-إلى)، أو فترتان باستراحة بينهما
    shift_one_from = models.TimeField(null=True, blank=True, verbose_name="بداية الفترة الأولى")
    shift_one_to = models.TimeField(null=True, blank=True, verbose_name="نهاية الفترة الأولى")
    is_two_shifts = models.BooleanField(
        default=False, verbose_name="دوام فترتين",
        help_text="فعّل إذا كان الدوام فترتين باستراحة بينهما.",
    )
    shift_two_from = models.TimeField(null=True, blank=True, verbose_name="بداية الفترة الثانية")
    shift_two_to = models.TimeField(null=True, blank=True, verbose_name="نهاية الفترة الثانية")
    housing = models.BooleanField(default=False, verbose_name="يشمل سكن")
    meals = models.BooleanField(default=False, verbose_name="يشمل تغذية")
    salary_offer = models.DecimalField(
        max_digits=10, decimal_places=2, null=True, blank=True,
        verbose_name="الأجر اليومي",
        help_text="اتركه فارغاً إذا كان الأجر بالاتفاق بعد المقابلة.",
    )
    # --- حقول التدريس (للمؤسسات التعليمية فقط — تُملأ عندما تكون الوظيفة تدريسية) ---
    sessions_per_week = models.PositiveIntegerField(
        null=True, blank=True,
        verbose_name="عدد الحصص المطلوبة بالأسبوع",
        help_text="مثال: 12 حصة أسبوعياً.",
    )
    lecture_duration_minutes = models.PositiveIntegerField(
        null=True, blank=True,
        verbose_name="مدة الحصة / المحاضرة (بالدقيقة)",
        help_text="مثال: 45 دقيقة للحصة المدرسية.",
    )
    notes = models.TextField(blank=True, verbose_name="ملاحظات إضافية")
    max_applicants = models.PositiveIntegerField(
        default=5,
        verbose_name="الحد الأقصى لطلبات التقديم",
        help_text="أقصى عدد للطلبات قبل إيقاف التقديم تلقائياً (0 = غير محدود)",
    )
    status = models.CharField(max_length=20, choices=Status.choices, default=Status.OPEN, verbose_name="حالة الوظيفة")
    expires_at = models.DateTimeField(
        null=True, blank=True, db_index=True,
        verbose_name="تاريخ انتهاء صلاحية الإعلان",
        help_text="بعد هذا التاريخ يتوقف استقبال الطلبات تلقائياً. تركه فارغاً يعني إعلاناً دائماً.",
    )
    expired_at = models.DateTimeField(
        null=True, blank=True, db_index=True,
        verbose_name="تاريخ الانتهاء / الأرشفة",
    )
    created_at = models.DateTimeField(auto_now_add=True)
    updated_at = models.DateTimeField(auto_now=True)

    class Meta:
        ordering = ["-created_at"]
        verbose_name = "إعلان وظيفة"
        verbose_name_plural = "إعلانات الوظائف"
        indexes = [
            models.Index(fields=["status", "created_at"], name="job_status_created_idx"),
        ]

    def __str__(self):
        return self.title

    def save(self, *args, **kwargs):
        super().save(*args, **kwargs)

    @property
    def is_teaching_job(self):
        """هل هذه وظيفة تدريسية؟ (حسب علامة الدور الفرعي)."""
        role = getattr(self, "activity_role", None)
        return bool(role and getattr(role, "is_teaching", False))

    def teaching_display(self):
        """نص التدريس: «12 حصة/أسبوع • الحصة 45 دقيقة»."""
        if not self.is_teaching_job:
            return ""
        parts = []
        if self.sessions_per_week:
            parts.append(f"{self.sessions_per_week} حصة/أسبوع")
        if self.lecture_duration_minutes:
            parts.append(f"الحصة {self.lecture_duration_minutes} دقيقة")
        return " • ".join(parts)

    def role_display(self):
        if self.activity_role:
            return self.activity_role.name
        if self.profession_required:
            return self.profession_required.name
        return self.title

    @staticmethod
    def _fmt_time(t):
        """تنسيق الوقت 8ص / 2:30م."""
        h, m = t.hour, t.minute
        suffix = "ص" if h < 12 else "م"
        h12 = h % 12 or 12
        return f"{h12}:{m:02d}{suffix}" if m else f"{h12}{suffix}"

    def schedule_display(self):
        """نص الدوام: «8ص - 2م» أو «فترتان: … (استراحة …)»."""
        if not (self.shift_one_from and self.shift_one_to):
            return ""
        first = f"{self._fmt_time(self.shift_one_from)} - {self._fmt_time(self.shift_one_to)}"
        if self.is_two_shifts and self.shift_two_from and self.shift_two_to:
            second = f"{self._fmt_time(self.shift_two_from)} - {self._fmt_time(self.shift_two_to)}"
            rest = f"{self._fmt_time(self.shift_one_to)} - {self._fmt_time(self.shift_two_from)}"
            return f"فترتان: {first}، {second} (استراحة {rest})"
        return first

    @property
    def applications_count(self):
        """عدد الطلبات المستلمة حالياً."""
        return self.applications.count()

    @property
    def is_applications_full(self):
        """هل تم استقبال الحد الأقصى من الطلبات المسموح بها؟"""
        if self.max_applicants and self.max_applicants > 0:
            return self.applications.count() >= self.max_applicants
        return False

    @property
    def remaining_applications_slots(self):
        """كم مقعد تقديم متبقٍ قبل الإغلاق؟"""
        if self.max_applicants and self.max_applicants > 0:
            return max(0, self.max_applicants - self.applications.count())
        return None

    @property
    def is_expired(self):
        """هل انتهت مدة الإعلان الزمنية أو تمت أرشفته كمنتهٍ؟"""
        return self.status == self.Status.EXPIRED or bool(self.expires_at and self.expires_at < timezone.now())

    @property
    def days_remaining(self):
        """الأيام المتبقية على بقاء الإعلان ساريًا (None = دائم)."""
        if not self.expires_at:
            return None
        if self.expires_at < timezone.now():
            return 0
        return max(0, (self.expires_at - timezone.now()).days + 1)

    @property
    def can_receive_applications(self):
        """هل تقبل الوظيفة تقديمات جديدة حالياً؟"""
        return self.status == self.Status.OPEN and not self.is_applications_full and not self.is_expired

    @property
    def effective_status_display(self):
        """حالة العرض الذكية: تظهر معلقة عند اكتمال الطلبات أو منتهية عند انقضاء المدة."""
        if self.status == self.Status.OPEN and self.is_expired:
            return "منتهية الصلاحية"
        if self.status == self.Status.OPEN and self.is_applications_full:
            return "معلقة (اكتملت الطلبات)"
        return self.get_status_display()


class Application(models.Model):
    """تقديم عامل أو متعلم على وظيفة معلنة"""

    class Status(models.TextChoices):
        PENDING = "pending", "⏳ قيد المراجعة"
        ACCEPTED = "accepted", "مقبول (تم منح الوظيفة)"
        REJECTED = "rejected", "مرفوض"

    job = models.ForeignKey(Job, on_delete=models.CASCADE, related_name="applications", verbose_name="الوظيفة")
    worker = models.ForeignKey(
        settings.AUTH_USER_MODEL, on_delete=models.CASCADE, related_name="job_applications", verbose_name="المتقدم"
    )
    message = models.TextField(blank=True, verbose_name="رسالة التقديم والنبذة")
    status = models.CharField(max_length=20, choices=Status.choices, default=Status.PENDING, verbose_name="الحالة")
    created_at = models.DateTimeField(auto_now_add=True)

    class Meta:
        ordering = ["-created_at"]
        verbose_name = "تقديم على وظيفة"
        verbose_name_plural = "طلبات التقديم على الوظائف"
        constraints = [
            models.UniqueConstraint(fields=["job", "worker"], name="unique_job_worker")
        ]
        indexes = [
            models.Index(fields=["job", "status"], name="app_job_status_idx"),
        ]

    def __str__(self):
        return f"{self.worker.display_name} -> {self.job.title}"


class DirectJobSeekRequest(models.Model):
    """طلب وظيفي مباشر يقدمه الباحث عن عمل (عامل أو متعلم) من الشاشة الرئيسية لاستهداف نشاط أو جهة محددة."""

    class Status(models.TextChoices):
        PENDING = "pending", "⏳ قيد المعالجة والعرض"
        CONTACTED = "contacted", "تم التواصل"
        HIRED = "hired", "تم التوظيف"
        CLOSED = "closed", "مغلق"

    class Track(models.TextChoices):
        PROFESSIONAL = "professional", "مهنة"
        ACADEMIC = "academic", "تخصص"

    user = models.ForeignKey(
        settings.AUTH_USER_MODEL,
        on_delete=models.CASCADE,
        related_name="direct_job_requests",
        verbose_name="مقدم الطلب",
    )
    activity = models.ForeignKey(
        "accounts.ShopActivity",
        on_delete=models.SET_NULL,
        null=True,
        blank=True,
        related_name="direct_requests",
        verbose_name="نوع النشاط / الجهة المطلوبة",
    )
    activity_role = models.ForeignKey(
        "accounts.ActivityRole",
        on_delete=models.SET_NULL,
        null=True,
        blank=True,
        related_name="direct_requests",
        verbose_name="الوظيفة الفرعية المحددة",
    )
    target_shop = models.ForeignKey(
        "accounts.ShopProfile",
        on_delete=models.SET_NULL,
        null=True,
        blank=True,
        related_name="direct_requests",
        verbose_name="محل / جهة محددة (اختياري)",
        help_text="إذا تُرك فارغاً، يُرسل الطلب كطلب عام لجميع أصحاب المحلات في هذا النشاط بالمدينة.",
    )
    target_institution = models.ForeignKey(
        "accounts.InstitutionProfile",
        on_delete=models.SET_NULL,
        null=True,
        blank=True,
        related_name="direct_requests",
        verbose_name="مؤسسة تعليمية محددة (اختياري)",
    )
    target_institution_type = models.ForeignKey(
        "accounts.InstitutionType",
        on_delete=models.SET_NULL,
        null=True,
        blank=True,
        related_name="direct_requests",
        verbose_name="نوع مؤسسة تعليمية مستهدف (اختياري)",
        help_text="إذا حُدد، يصل الطلب لجميع المؤسسات من هذا النوع.",
    )
    seek_track = models.CharField(
        max_length=20, choices=Track.choices, default=Track.PROFESSIONAL, db_index=True,
        verbose_name="مسار الطلب",
        help_text="هل قُدم الطلب بناءً على المهنة أم التخصص الأكاديمي.",
    )
    matched_term = models.CharField(
        max_length=150, blank=True, default="",
        verbose_name="المصطلح المطابق",
        help_text="المهنة أو التخصص الذي طابق الوظيفة الفرعية وقت إنشاء الطلب.",
    )
    city = models.CharField(max_length=100, blank=True, verbose_name="المدينة المستهدفة للعمل")
    qualification_or_skills = models.CharField(max_length=255, blank=True, verbose_name="المؤهل أو سنوات الخبرة")
    notes = models.TextField(blank=True, verbose_name="ملاحظات ورسالة للجهة")
    status = models.CharField(max_length=20, choices=Status.choices, default=Status.PENDING, verbose_name="حالة الطلب")
    is_free_quota_used = models.BooleanField(default=True, verbose_name="تم استخدام الطلب المجاني")
    expires_at = models.DateTimeField(
        null=True, blank=True, db_index=True,
        verbose_name="تاريخ انتهاء صلاحية الطلب",
        help_text="بعد هذا التاريخ يصبح الطلب غير مرئي لأصحاب العمل ويُحذف تلقائياً حسب الإعدادات.",
    )
    created_at = models.DateTimeField(auto_now_add=True)

    class Meta:
        ordering = ["-created_at"]
        verbose_name = "طلب توظيف مباشر"
        verbose_name_plural = "طلبات التوظيف المباشرة (الشاشة الرئيسية)"
        indexes = [
            models.Index(fields=["status", "created_at"], name="seek_status_created_idx"),
        ]

    def __str__(self):
        if self.activity_role:
            role_name = self.activity_role.name
        elif self.activity_id:
            role_name = self.activity.name
        elif self.target_institution_type_id:
            role_name = self.target_institution_type.name
        else:
            role_name = "طلب عام"
        return f"طلب {role_name} — {self.user.display_name}"

    def save(self, *args, **kwargs):
        super().save(*args, **kwargs)

    @property
    def is_expired(self):
        return bool(self.expires_at and self.expires_at < timezone.now())

    @property
    def days_remaining(self):
        if not self.expires_at:
            return None
        if self.expires_at < timezone.now():
            return 0
        return max(0, (self.expires_at - timezone.now()).days + 1)

    @property
    def track_label(self):
        return "تخصص" if self.seek_track == self.Track.ACADEMIC else "مهنة"

    @property
    def matched_term_display(self):
        if self.matched_term:
            return self.matched_term
        if self.activity_role_id and self.activity_role:
            return self.activity_role.name
        if self.target_institution_type_id and self.target_institution_type:
            return self.target_institution_type.name
        return ""

    @property
    def target_category(self):
        """فئة الجهة المستهدفة دون كشف هويتها: محل / مؤسسة / جهة عامة."""
        if self.target_shop_id:
            return "shop"
        if self.target_institution_id:
            return "institution"
        if self.activity_id:
            return "activity"
        if self.target_institution_type_id:
            return "institution_type"
        return "general"

    @property
    def category_label(self):
        return {
            "shop": "محل تجاري",
            "institution": "مؤسسة تعليمية",
            "activity": "نشاط تجاري",
            "institution_type": "مؤسسة تعليمية",
            "general": "جهة متاحة",
        }.get(self.target_category, "جهة متاحة")

    @property
    def category_icon(self):
        return "🏪" if self.target_category in {"shop", "activity"} else ("🏫" if self.target_category != "general" else "📋")


from django.db.models.signals import post_delete, post_save
from django.dispatch import receiver


@receiver([post_save, post_delete], sender=DirectJobSeekRequest)
def _invalidate_seek_inbox_on_change(sender, **kwargs):
    from .services import invalidate_seek_inbox_cache

    invalidate_seek_inbox_cache()


