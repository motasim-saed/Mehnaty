from django.conf import settings
from django.db import models


class Job(models.Model):
    """طلب وظيفة ينشره صاحب المحل - يراه العمال فقط"""

    class Status(models.TextChoices):
        OPEN = "open", "مفتوح"
        IN_PROGRESS = "in_progress", "قيد التنفيذ"
        DONE = "done", "مكتمل / تم منح الوظيفة"
        CLOSED = "closed", "مغلق"

    shop_owner = models.ForeignKey(
        settings.AUTH_USER_MODEL, on_delete=models.CASCADE, related_name="posted_jobs"
    )
    title = models.CharField(max_length=200, verbose_name="عنوان الوظيفة")
    description = models.TextField(verbose_name="وصف العمل المطلوب")
    profession_required = models.CharField(max_length=100, verbose_name="المهنة المطلوبة")
    city = models.CharField(max_length=100, blank=True, verbose_name="المدينة")
    salary_offer = models.DecimalField(
        max_digits=10, decimal_places=2, null=True, blank=True, verbose_name="الأجر المعروض"
    )
    status = models.CharField(max_length=20, choices=Status.choices, default=Status.OPEN)
    created_at = models.DateTimeField(auto_now_add=True)
    updated_at = models.DateTimeField(auto_now=True)

    class Meta:
        ordering = ["-created_at"]

    def __str__(self):
        return self.title


class Application(models.Model):
    """تقديم عامل على وظيفة"""

    class Status(models.TextChoices):
        PENDING = "pending", "قيد المراجعة"
        ACCEPTED = "accepted", "مقبول (تم منح الوظيفة)"
        REJECTED = "rejected", "مرفوض"

    job = models.ForeignKey(Job, on_delete=models.CASCADE, related_name="applications")
    worker = models.ForeignKey(
        settings.AUTH_USER_MODEL, on_delete=models.CASCADE, related_name="job_applications"
    )
    message = models.TextField(blank=True, verbose_name="رسالة التقديم")
    status = models.CharField(max_length=20, choices=Status.choices, default=Status.PENDING)
    created_at = models.DateTimeField(auto_now_add=True)

    class Meta:
        ordering = ["-created_at"]
        constraints = [
            models.UniqueConstraint(fields=["job", "worker"], name="unique_job_worker")
        ]

    def __str__(self):
        return f"{self.worker.username} -> {self.job.title}"
