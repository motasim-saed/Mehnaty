from django.contrib import admin
from django.utils.html import format_html

from .models import Application, DirectJobSeekRequest, Job


@admin.register(Job)
class JobAdmin(admin.ModelAdmin):
    list_display = (
        "title",
        "shop_owner",
        "activity",
        "activity_role",
        "target_worker",
        "city",
        "salary_offer",
        "status_badge",
        "created_at",
    )
    list_filter = ("status", "activity", "target_worker", "city", "created_at")
    search_fields = ("title", "description", "shop_owner__username", "shop_owner__full_name", "city")

    @admin.display(description="الحالة")
    def status_badge(self, obj):
        if obj.status == Job.Status.OPEN:
            return format_html('<span class="admin-badge badge-green">مفتوح</span>')
        elif obj.status == Job.Status.DONE:
            return format_html('<span class="admin-badge badge-blue">تم التوظيف</span>')
        return format_html('<span class="admin-badge badge-gray">{}</span>', obj.get_status_display())


@admin.register(Application)
class ApplicationAdmin(admin.ModelAdmin):
    list_display = ("job", "worker", "status_badge", "created_at")
    list_filter = ("status", "created_at")
    search_fields = ("job__title", "worker__username", "worker__full_name", "message")

    @admin.display(description="الحالة")
    def status_badge(self, obj):
        if obj.status == Application.Status.ACCEPTED:
            return format_html('<span class="admin-badge badge-green">مقبول</span>')
        elif obj.status == Application.Status.REJECTED:
            return format_html('<span class="admin-badge badge-red">مرفوض</span>')
        return format_html('<span class="admin-badge badge-amber">قيد المراجعة</span>')


@admin.register(DirectJobSeekRequest)
class DirectJobSeekRequestAdmin(admin.ModelAdmin):
    list_display = (
        "user",
        "activity",
        "activity_role",
        "target_display",
        "city",
        "status_badge",
        "created_at",
    )
    list_filter = ("status", "activity", "city", "created_at")
    search_fields = ("user__username", "user__full_name", "user__phone", "city", "notes")

    @admin.display(description="الجهة المستهدفة")
    def target_display(self, obj):
        if obj.target_shop:
            return f"محل: {obj.target_shop.shop_name}"
        if obj.target_institution:
            return f"مؤسسة: {obj.target_institution.institution_name}"
        return "طلب عام لجميع أصحاب المحلات 📢"

    @admin.display(description="الحالة")
    def status_badge(self, obj):
        if obj.status == DirectJobSeekRequest.Status.HIRED:
            return format_html('<span class="admin-badge badge-green">تم التوظيف 🎉</span>')
        elif obj.status == DirectJobSeekRequest.Status.CONTACTED:
            return format_html('<span class="admin-badge badge-blue">تم التواصل 📞</span>')
        return format_html('<span class="admin-badge badge-amber">قيد العرض ⏳</span>')

