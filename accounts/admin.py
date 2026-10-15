from django.contrib import admin
from django.contrib.auth.admin import UserAdmin as BaseUserAdmin
from django.utils import timezone
from django.utils.html import format_html

from .models import (
    ActivityRole,
    InstitutionProfile,
    InstitutionType,
    PlatformSettings,
    Profession,
    ShopActivity,
    ShopProfile,
    Specialization,
    SubscriptionPlan,
    User,
    UserSubscription,
    WorkerProfile,
)


@admin.register(PlatformSettings)
class PlatformSettingsAdmin(admin.ModelAdmin):
    list_display = (
        "site_name",
        "free_mode_status",
        "default_free_days",
        "default_free_job_requests",
        "max_shop_selections",
        "default_free_job_posts",
        "support_phone",
    )
    fieldsets = (
        (
            "🌟 إعدادات الوضع المجاني الشامل",
            {
                "fields": ("free_mode_enabled", "site_name"),
                "description": "تفعيل هذا الخيار يجعل المنصة مجانية 100% لجميع المستخدمين والوظائف بدون أي قيود.",
            },
        ),
        (
            "🎁 الفترة التجريبية المجانية للحسابات الجديدة",
            {
                "fields": (
                    "default_free_days",
                    "default_free_job_requests",
                    "default_free_job_posts",
                    "default_free_applicant_unlocks",
                    "max_shop_selections",
                ),
                "description": "تحديد عدد الأيام المجانية وعدد الطلبات المتاحة فور إنشاء أي حساب جديد.",
            },
        ),
        (
            "📞 قنوات الدعم والسداد",
            {
                "fields": ("support_phone", "support_whatsapp", "subscription_terms_note"),
            },
        ),
    )

    @admin.display(description="الوضع الحالي للمنصة")
    def free_mode_status(self, obj):
        if obj.free_mode_enabled:
            return format_html(
                '<span class="admin-badge admin-badge-lg badge-green">🟢 مجاني شامل ومفتوح</span>'
            )
        return format_html(
            '<span class="admin-badge admin-badge-lg badge-blue">💼 نظام باقات واشتراكات</span>'
        )

    def has_add_permission(self, request):
        # السماح بصف واحد فقط للإعدادات
        if self.model.objects.exists():
            return False
        return super().has_add_permission(request)


@admin.register(SubscriptionPlan)
class SubscriptionPlanAdmin(admin.ModelAdmin):
    list_display = (
        "name",
        "target_role",
        "duration_days_display",
        "price_display",
        "is_free_badge",
        "job_requests_limit_display",
        "job_posts_limit_display",
        "is_active",
        "order",
    )
    list_filter = ("target_role", "is_free", "is_active", "duration_days")
    search_fields = ("name", "badge", "features")
    list_editable = ("is_active", "order")

    fieldsets = (
        ("📌 بيانات الباقة الأساسية", {"fields": ("name", "badge", "target_role", "order", "is_active")}),
        (
            "💰 السعر والمدة",
            {
                "fields": ("duration_days", "price", "is_free"),
                "description": "حدد عدد الأيام والسعر. إذا كانت باقة مجانية ترويجية فعّل خيار مجانية.",
            },
        ),
        (
            "🎯 حدود الاستخدام خلال فترة الباقة",
            {
                "fields": ("job_requests_limit", "job_posts_limit", "applicant_unlocks_limit"),
                "description": "أدخل 0 إذا كان الاستخدام غير محدود (Unlimited).",
            },
        ),
        ("✨ المزايا والنقاط التسويقية", {"fields": ("features",)}),
    )

    @admin.display(description="المدة")
    def duration_days_display(self, obj):
        return f"{obj.duration_days} يوم"

    @admin.display(description="السعر")
    def price_display(self, obj):
        if obj.is_free or obj.price == 0:
            return format_html('<span class="text-free">مجانية 🎁</span>')
        return format_html('<span class="text-price">{} ريال</span>', obj.price)

    @admin.display(description="النوع")
    def is_free_badge(self, obj):
        if obj.is_free:
            return format_html('<span class="admin-badge badge-free">مجانية</span>')
        return format_html('<span class="admin-badge badge-paid">مدفوعة</span>')

    @admin.display(description="طلبات الوظائف")
    def job_requests_limit_display(self, obj):
        return "غير محدود ∞" if obj.job_requests_limit == 0 else f"{obj.job_requests_limit} طلب"

    @admin.display(description="نشر الوظائف")
    def job_posts_limit_display(self, obj):
        return "غير محدود ∞" if obj.job_posts_limit == 0 else f"{obj.job_posts_limit} وظيفة"


@admin.register(UserSubscription)
class UserSubscriptionAdmin(admin.ModelAdmin):
    list_display = (
        "user",
        "plan",
        "status_badge",
        "remaining_days_display",
        "usage_summary",
        "is_paid",
        "start_date",
        "end_date",
    )
    list_filter = ("status", "is_paid", "plan", "start_date")
    search_fields = ("user__username", "user__full_name", "user__phone", "notes")
    raw_id_fields = ("user",)

    @admin.display(description="الحالة")
    def status_badge(self, obj):
        if obj.is_valid():
            return format_html('<span class="admin-badge badge-green">✅ نشط</span>')
        elif obj.status == UserSubscription.Status.CANCELLED:
            return format_html('<span class="admin-badge badge-red">❌ ملغي</span>')
        return format_html('<span class="admin-badge badge-gray">⌛ منتهي</span>')

    @admin.display(description="الأيام المتبقية")
    def remaining_days_display(self, obj):
        days = obj.remaining_days()
        if days > 0:
            return format_html('<span class="text-days-ok">{} يوم</span>', days)
        return format_html('<span class="text-expired">منتهي</span>')

    @admin.display(description="الاستهلاك")
    def usage_summary(self, obj):
        return f"طلبات: {obj.job_requests_used} | إعلانات: {obj.job_posts_used}"


@admin.action(description="✅ اعتماد وتوثيق الحسابات المحددة")
def mark_users_as_verified(modeladmin, request, queryset):
    updated = queryset.update(
        verification_status=User.VerificationStatus.VERIFIED,
        verified_at=timezone.now(),
    )
    modeladmin.message_user(request, f"تم اعتماد وتوثيق {updated} حساب بنجاح.")


@admin.action(description="⏳ إعادة الحسابات المحددة إلى قيد المراجعة")
def mark_users_as_pending(modeladmin, request, queryset):
    updated = queryset.update(
        verification_status=User.VerificationStatus.PENDING,
    )
    modeladmin.message_user(request, f"تم تحويل {updated} حساب إلى قيد المراجعة.")


@admin.register(User)
class UserAdmin(BaseUserAdmin):
    list_display = (
        "username",
        "full_name",
        "role",
        "phone",
        "city",
        "free_jobs_quota",
        "is_subscribed",
        "verification_badge",
        "verified_at",
        "is_active",
        "is_staff",
    )
    list_filter = ("verification_status", "role", "is_subscribed", "city", "is_active")
    search_fields = ("username", "full_name", "phone", "email")
    actions = [mark_users_as_verified, mark_users_as_pending]

    fieldsets = BaseUserAdmin.fieldsets + (
        ("بيانات مهنتي", {"fields": ("role", "full_name", "phone", "whatsapp", "city")}),
        (
            "💼 رصيد التقديم والاشتراكات",
            {
                "fields": (
                    "free_jobs_quota",
                    "is_subscribed",
                    "subscription_expires_at",
                ),
                "description": "إدارة رصيد الطلبات المجانية والاشتراكات للمستخدمين.",
            },
        ),
        (
            "🛡️ إدارة التوثيق والتحقق (فريق الدعم)",
            {
                "fields": (
                    "verification_status",
                    "verification_issue_field",
                    "verification_rejection_reason",
                    "verified_at",
                ),
                "description": "يمكنك هنا اعتماد الحساب، أو رفضه مع تحديد موضع الخلل ورسالة توجيهية للمستخدم لتعديل بياناته دون حذف حسابه.",
            },
        ),
    )

    @admin.display(description="حالة التوثيق")
    def verification_badge(self, obj):
        if obj.verification_status == User.VerificationStatus.VERIFIED:
            return format_html(
                '<span class="admin-badge admin-badge-lg badge-green">✅ موثّق</span>'
            )
        elif obj.verification_status == User.VerificationStatus.REJECTED:
            return format_html(
                '<span class="admin-badge admin-badge-lg badge-red" title="{}">⚠️ يحتاج تصحيح</span>',
                obj.verification_rejection_reason or "بيانات غير مكتملة",
            )
        return format_html(
            '<span class="admin-badge admin-badge-lg badge-amber">⏳ قيد المراجعة</span>'
        )


@admin.register(WorkerProfile)
class WorkerProfileAdmin(admin.ModelAdmin):
    list_display = (
        "user",
        "worker_type",
        "gender",
        "profession",
        "specialization",
        "spec_main",
        "university",
        "national_id",
        "id_image_preview",
    )
    list_filter = ("worker_type", "gender", "profession", "spec_main", "graduation_year", "how_heard", "university")
    search_fields = ("user__username", "user__full_name", "national_id", "user__phone", "specialization", "university")
    readonly_fields = ("id_image_preview_large",)

    @admin.display(description="معاينة البطاقة")
    def id_image_preview(self, obj):
        if obj.id_image:
            return format_html(
                '<a href="{}" target="_blank"><img src="{}" class="admin-thumb" /></a>',
                obj.id_image.url,
                obj.id_image.url,
            )
        return "-"

    @admin.display(description="معاينة البطاقة بالحجم الكامل")
    def id_image_preview_large(self, obj):
        if obj.id_image:
            return format_html(
                '<a href="{}" target="_blank"><img src="{}" class="admin-thumb-lg" /></a>',
                obj.id_image.url,
                obj.id_image.url,
            )
        return "لا توجد صورة مرفوعة"


@admin.register(ShopProfile)
class ShopProfileAdmin(admin.ModelAdmin):
    list_display = ("shop_name", "user", "activity", "commercial_reg_no", "id_image_preview", "shop_image_preview")
    list_filter = ("activity",)
    search_fields = ("shop_name", "user__username", "user__phone", "commercial_reg_no")
    readonly_fields = ("id_image_preview_large", "shop_image_preview_large")

    @admin.display(description="معاينة البطاقة")
    def id_image_preview(self, obj):
        if obj.id_image:
            return format_html(
                '<a href="{}" target="_blank"><img src="{}" class="admin-thumb" /></a>',
                obj.id_image.url,
                obj.id_image.url,
            )
        return "-"

    @admin.display(description="معاينة المحل")
    def shop_image_preview(self, obj):
        if obj.shop_image:
            return format_html(
                '<a href="{}" target="_blank"><img src="{}" class="admin-thumb" /></a>',
                obj.shop_image.url,
                obj.shop_image.url,
            )
        return "-"

    @admin.display(description="معاينة البطاقة (كبير)")
    def id_image_preview_large(self, obj):
        if obj.id_image:
            return format_html(
                '<a href="{}" target="_blank"><img src="{}" class="admin-thumb-lg" /></a>',
                obj.id_image.url,
                obj.id_image.url,
            )
        return "لا توجد صورة مرفوعة"

    @admin.display(description="معاينة المحل (كبير)")
    def shop_image_preview_large(self, obj):
        if obj.shop_image:
            return format_html(
                '<a href="{}" target="_blank"><img src="{}" class="admin-thumb-lg" /></a>',
                obj.shop_image.url,
                obj.shop_image.url,
            )
        return "لا توجد صورة مرفوعة"


@admin.register(Profession)
class ProfessionAdmin(admin.ModelAdmin):
    list_display = ("name", "code", "icon", "is_active")
    list_filter = ("is_active",)
    search_fields = ("name", "code")


@admin.register(Specialization)
class SpecializationAdmin(admin.ModelAdmin):
    list_display = ("name", "code", "icon", "is_active")
    list_filter = ("is_active",)
    search_fields = ("name", "code")
    list_editable = ("is_active",)


class ActivityRoleInline(admin.TabularInline):
    model = ActivityRole
    extra = 2
    fields = ("name", "icon", "is_academic", "is_active", "description")


@admin.register(ShopActivity)
class ShopActivityAdmin(admin.ModelAdmin):
    list_display = ("name", "icon", "roles_count", "is_active", "created_at")
    list_filter = ("is_active",)
    search_fields = ("name", "description")
    inlines = [ActivityRoleInline]

    @admin.display(description="عدد الوظائف الفرعية")
    def roles_count(self, obj):
        count = obj.roles.count()
        return format_html(
            '<span class="admin-badge badge-count">{} وظيفة</span>',
            count,
        )


@admin.register(ActivityRole)
class ActivityRoleAdmin(admin.ModelAdmin):
    list_display = ("name", "activity", "icon", "is_academic_badge", "is_active", "created_at")
    list_filter = ("activity", "is_academic", "is_active")
    search_fields = ("name", "activity__name", "description")
    list_editable = ("is_active",)

    @admin.display(description="الفئة المستهدفة")
    def is_academic_badge(self, obj):
        if obj.is_academic:
            return format_html(
                '<span class="admin-badge badge-academic">🎓 أكاديمي / متعلم</span>'
            )
        return format_html(
            '<span class="admin-badge badge-craft">🔧 مهني / حرفي</span>'
        )


@admin.register(InstitutionType)
class InstitutionTypeAdmin(admin.ModelAdmin):
    list_display = ("name", "icon", "is_active", "created_at")
    list_filter = ("is_active",)
    search_fields = ("name",)
    list_editable = ("is_active",)


@admin.register(InstitutionProfile)
class InstitutionProfileAdmin(admin.ModelAdmin):
    list_display = (
        "institution_name",
        "user",
        "institution_type",
        "institution_phone",
        "commercial_reg_no",
        "id_image_preview",
        "institution_image_preview",
    )
    list_filter = ("institution_type",)
    search_fields = ("institution_name", "user__username", "user__phone", "institution_phone", "commercial_reg_no")
    readonly_fields = ("id_image_preview_large", "institution_image_preview_large")

    @admin.display(description="بطاقة المسؤول")
    def id_image_preview(self, obj):
        if obj.id_image:
            return format_html(
                '<a href="{}" target="_blank"><img src="{}" class="admin-thumb" /></a>',
                obj.id_image.url,
                obj.id_image.url,
            )
        return "-"

    @admin.display(description="صورة المؤسسة")
    def institution_image_preview(self, obj):
        if obj.institution_image:
            return format_html(
                '<a href="{}" target="_blank"><img src="{}" class="admin-thumb" /></a>',
                obj.institution_image.url,
                obj.institution_image.url,
            )
        return "-"

    @admin.display(description="بطاقة المسؤول (كبير)")
    def id_image_preview_large(self, obj):
        if obj.id_image:
            return format_html(
                '<a href="{}" target="_blank"><img src="{}" class="admin-thumb-lg" /></a>',
                obj.id_image.url,
                obj.id_image.url,
            )
        return "لا توجد صورة مرفوعة"

    @admin.display(description="صورة المؤسسة (كبير)")
    def institution_image_preview_large(self, obj):
        if obj.institution_image:
            return format_html(
                '<a href="{}" target="_blank"><img src="{}" class="admin-thumb-lg" /></a>',
                obj.institution_image.url,
                obj.institution_image.url,
            )
        return "لا توجد صورة مرفوعة"
