"""إدارة الوظائف — فورمات جانغو الأصلية فقط."""

from django.contrib import admin
from django.utils.html import format_html

from .models import Application, DirectJobSeekRequest, Job


def _badge(text, bg="#64748b"):
    return format_html(
        '<span style="display:inline-block;padding:2px 10px;border-radius:9999px;'
        "font-weight:700;font-size:12px;background:{};color:#fff;white-space:nowrap;\">{}</span>",
        bg,
        text,
    )


@admin.register(Job)
class JobAdmin(admin.ModelAdmin):
    list_display = (
        "title", "shop_owner", "activity", "activity_role", "teaching_info",
        "target_worker", "city", "salary_offer", "max_applicants",
        "expires_at", "validity_badge", "status_badge", "created_at",
    )
    list_editable = ("max_applicants", "expires_at")
    list_filter = (
        "status", "activity", "activity_role__is_teaching", "target_worker",
        "city", "expires_at", "created_at",
    )
    search_fields = ("title", "description", "shop_owner__username", "shop_owner__full_name", "city")
    date_hierarchy = "created_at"
    list_per_page = 30

    @admin.display(description="الحالة")
    def status_badge(self, obj):
        if obj.is_expired and obj.status == Job.Status.OPEN:
            return _badge("منتهي الصلاحية", bg="#dc2626")
        if obj.status == Job.Status.OPEN:
            return _badge("مفتوح", bg="#059669")
        if obj.status == Job.Status.DONE:
            return _badge("تم التوظيف", bg="#2563eb")
        return _badge(obj.get_status_display())

    @admin.display(description="المدة المتبقية")
    def validity_badge(self, obj):
        days = obj.days_remaining
        if days is None:
            return _badge("دائم", bg="#64748b")
        if days <= 0:
            return _badge("انتهى", bg="#dc2626")
        return _badge(f"{days} يوم", bg="#0ea5e9")

    @admin.display(description="التدريس")
    def teaching_info(self, obj):
        if obj.is_teaching_job:
            return _badge(obj.teaching_display() or "تدريس", bg="#7c3aed")
        return "—"


@admin.register(Application)
class ApplicationAdmin(admin.ModelAdmin):
    list_display = ("job", "worker", "status_badge", "created_at")
    list_filter = ("status", "created_at")
    search_fields = ("job__title", "worker__username", "worker__full_name", "message")
    date_hierarchy = "created_at"
    list_per_page = 30

    @admin.display(description="الحالة")
    def status_badge(self, obj):
        if obj.status == Application.Status.ACCEPTED:
            return _badge("مقبول", bg="#059669")
        if obj.status == Application.Status.REJECTED:
            return _badge("مرفوض", bg="#dc2626")
        return _badge("قيد المراجعة", bg="#d97706")


@admin.register(DirectJobSeekRequest)
class DirectJobSeekRequestAdmin(admin.ModelAdmin):
    list_display = (
        "user", "seek_track", "matched_term", "activity", "activity_role",
        "target_display", "city", "expires_at", "status_badge", "created_at",
    )
    list_filter = (
        "status", "seek_track", "activity", "activity_role",
        "city", "expires_at", "created_at",
    )
    search_fields = ("user__username", "user__full_name", "user__phone", "city", "notes")
    date_hierarchy = "created_at"
    list_per_page = 30

    @admin.display(description="الجهة المستهدفة")
    def target_display(self, obj):
        if obj.target_shop:
            return f"محل: {obj.target_shop.shop_name}"
        if obj.target_institution:
            return f"مؤسسة: {obj.target_institution.institution_name}"
        return "طلب عام لجميع أصحاب المحلات"

    @admin.display(description="الحالة")
    def status_badge(self, obj):
        if obj.is_expired:
            return _badge("منتهي / غير مرئي", bg="#dc2626")
        if obj.status == DirectJobSeekRequest.Status.HIRED:
            return _badge("تم التوظيف", bg="#059669")
        if obj.status == DirectJobSeekRequest.Status.CONTACTED:
            return _badge("تم التواصل", bg="#2563eb")
        return _badge("قيد العرض ⏳", bg="#d97706")
