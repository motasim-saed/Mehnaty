"""إدارة مِهنَتي — تعتمد بالكامل على فورمات جانغو الأصلية (بدون صفحات HTML/CSS يدوية)."""

from datetime import timedelta

from django import forms
from django.contrib import admin, messages
from django.contrib.auth.admin import UserAdmin as BaseUserAdmin
from django.shortcuts import get_object_or_404, redirect, render
from django.urls import path, reverse
from django.utils import timezone
from django.utils.html import format_html, format_html_join
from django.utils.safestring import mark_safe
from .models import (

    HelpText,
    PaymentWallet,
    AcademicWorkerUser,
    ActivityRole,
    ActivityRoleActivityLink,
    ActivityRoleInstitutionLink,
    ActivityRoleInstitutionTypeLink,
    ActivityRoleRequest,
    ActivityRoleShopLink,
    CraftWorkerUser,
    City,
    College,
    DirectoryUnlock,
    InstitutionProfile,
    InstitutionType,
    InstitutionUser,
    Notification,
    NotificationRecipient,
    PendingVerificationUser,
    PlatformDiscoverySource,
    PlatformSettings,
    Profession,
    ProfessionCategory,
    ReferralRecord,
    ShopActivity,
    ShopActivityCategory,
    ShopProfile,
    ShopUser,
    Skill,
    SkillOption,
    Specialization,
    SubscriptionPlan,
    User,
    UserSubscription,
    WebPushDevice,
    WorkerProfile,
)

class ProfessionCountFilter(admin.SimpleListFilter):
    title = "المهنة (مع العدد)"
    parameter_name = "profession_count"

    def lookups(self, request, model_admin):
        from django.core.cache import cache
        cached = cache.get("admin_profession_count_lookups")
        if cached is not None:
            return cached
        from django.db.models import Count
        qs = Profession.objects.annotate(c=Count("primary_workers"))
        res = [(str(p.pk), f"{p.name} ({p.c})") for p in qs]
        cache.set("admin_profession_count_lookups", res, 300)
        return res

    def queryset(self, request, queryset):
        if self.value():
            return queryset.filter(profession_id=self.value())
        return queryset
admin.site.site_header = "مِهنَتي — إدارة المنصة"
admin.site.site_title = "مِهنَتي | الإدارة"
admin.site.index_title = "لوحة إدارة مِهنَتي"


# ---------- أدوات مساعدة للشارات (inline styles فقط — بدون ملفات CSS) ----------
def badge(text, bg="#64748b", fg="#ffffff"):
    return format_html(
        '<span style="display:inline-block;padding:2px 10px;border-radius:9999px;'
        "font-weight:700;font-size:12px;background:{};color:{};white-space:nowrap;\">{}</span>",
        bg,
        fg,
        text,
    )


def thumb(url, width=58, height=44, radius=6):
    if not url:
        return mark_safe('<span style="color:#94a3b8;font-size:11px;">—</span>')
    return format_html(
        '<a href="{}" target="_blank" title="اضغط لفتح الصورة بالحجم الكامل">'
        '<img src="{}" style="height:{}px;width:{}px;object-fit:cover;border-radius:{}px;'
        'border:1.5px solid #cbd5e1;box-shadow:0 1px 3px rgba(0,0,0,0.1);vertical-align:middle;" /></a>',
        url,
        url,
        height,
        width,
        radius,
    )


class PlatformSettingsAdminForm(forms.ModelForm):
    """فورم إعدادات المنصة مع دعم إدخال مدة الوضع المجاني بالأيام أو بتاريخ انتهاء."""

    free_mode_days = forms.IntegerField(
        required=False,
        min_value=0,
        label="أو مدة الوضع المجاني (عدد الأيام)",
        help_text="أدخل عدد الأيام ليُحسب تاريخ الانتهاء تلقائياً من الآن. اتركه 0 لاستخدام التاريخ المكتوب أعلاه.",
        widget=forms.NumberInput(attrs={"placeholder": "مثال: 7"}),
    )

    class Meta:
        model = PlatformSettings
        fields = "__all__"

    def clean(self):
        cleaned = super().clean()
        days = cleaned.get("free_mode_days") or 0
        if days > 0 and cleaned.get("free_mode_enabled"):
            cleaned["free_mode_expires_at"] = timezone.now() + timedelta(days=days)
        return cleaned


# ================= إعدادات المنصة =================
@admin.register(PlatformSettings)
class PlatformSettingsAdmin(admin.ModelAdmin):
    form = PlatformSettingsAdminForm
    list_display = ("site_name", "free_mode_status", "default_job_ad_validity_days", "support_phone")
    list_per_page = 20

    fieldsets = (
        ("الوضع المجاني الشامل", {
            "fields": ("free_mode_enabled", "free_mode_expires_at", "free_mode_days", "site_name"),
            "description": "فعّل الوضع المجاني ثم حدّد تاريخ انتهائه، أو أدخل عدد الأيام ليُحسب التاريخ تلقائياً. بعد انتهاء المدة يعود نظام الباقات تلقائياً. اترك التاريخ فارغاً ليبقى الوضع المجاني مفتوحاً بدون حد زمني.",
        }),
        ("الباقة المجانية الافتراضية لكل مستخدم جديد", {
            "fields": (
                "default_plan_professional",
                "default_plan_academic",
                "default_plan_shop",
                "default_plan_institution",
            ),
            "description": "اختر الباقة المجانية التي تُمنح تلقائياً لكل حساب جديد فور توثيقه حسب فئته. الأرقام (عدد الوظائف المنشورة، الكوادر المفتوحة، الطلبات المتاحة والمدة) تُؤخذ مباشرة من الباقة نفسها التي يضبطها الأدمن.",
        }),
        ("صلاحية الإعلانات وطلبات التوظيف", {
            "fields": (
                "max_shop_selections",
                "default_max_job_applicants",
                "default_job_ad_validity_days",
                "direct_seek_validity_days",
                "direct_seek_auto_delete",
            ),
            "description": "المدة العامة لبقاء إعلان الوظيفة وطلب التوظيف المباشر، وحد المتقدمين الافتراضي، وأقصى عدد محلات يختارها العامل. يمكن تخصيص كل باقة من شاشة الباقات.",
        }),
        ("نظام النشر والمكافآت (الإحالات)", {
            "fields": ("referral_banner_enabled", "referral_banner_text", "referral_reward_target"),
            "description": "التحكم في شريط مكافأة النشر بصفحة الباقات وعدد المستخدمين المطلوب تسجيلهم للحصول على باقة مجانية.",
        }),
        ("الدعم والسداد", {
            "fields": (
                "support_country_code",
                "support_phone",
                "support_whatsapp",
                "support_telegram",
                "subscription_terms_note",
            ),
            "description": "يمكن تغيير رمز الدولة (مثل 967 لليمن أو 966 للسعودية أو أي رمز دولة آخر) وإدخال رقم الدعم والواتساب وحساب التليجرام.",
        }),
        ("إلزام إكمال البيانات بعد حد معين من الاستخدام", {
            "fields": (
                "complete_profile_after_job_posts",
                "complete_profile_after_job_requests",
                "complete_profile_after_job_opens",
                "complete_profile_after_profile_opens",
                "unverified_employer_max_requests",
            ),
            "description": "حدد عدد العمليات المسموحة للمستخدم قبل إلزامه بإكمال بيانات ملفه الشخصي (القيمة 0 تعني بدون إلزام).",
        }),
    )

    @admin.display(description="الوضع الحالي")
    def free_mode_status(self, obj):
        if obj.is_free_mode_active:
            if obj.free_mode_expires_at:
                return badge(f"مجاني حتى {timezone.localtime(obj.free_mode_expires_at).strftime('%Y/%m/%d %H:%M')}", bg="#059669")
            return badge("مجاني شامل ومفتوح", bg="#059669")
        if obj.free_mode_enabled and obj.free_mode_expires_at:
            return badge("انتهى الوضع المجاني", bg="#dc2626")
        return badge("نظام باقات واشتراكات", bg="#2563eb")

    def has_add_permission(self, request):
        if self.model.objects.exists():
            return False
        return super().has_add_permission(request)


# ================= محافظ الدفع =================
@admin.register(PaymentWallet)
class PaymentWalletAdmin(admin.ModelAdmin):
    list_display = ("icon_display", "name", "account_number", "account_name", "is_active", "order")
    list_filter = ("is_active",)
    search_fields = ("name", "account_number", "account_name")
    list_editable = ("is_active", "order")
    list_per_page = 25
    ordering = ("order", "name")

    fieldsets = (
        ("بيانات المحفظة", {
            "fields": ("name", "icon", "account_number", "account_name"),
        }),
        ("تعليمات الدفع", {
            "fields": ("payment_note",),
            "description": "اكتب التعليمات التي ستظهر للمستخدم بعد اختيار هذه المحفظة للدفع.",
        }),
        ("الحالة والترتيب", {
            "fields": ("is_active", "order"),
        }),
    )

    def icon_display(self, obj):
        return format_html(
            '<span style="font-size:1.5rem;">{}</span>',
            obj.icon or "💳"
        )
    icon_display.short_description = "الأيقونة"


# ================= الباقات =================
@admin.register(SubscriptionPlan)
class SubscriptionPlanAdmin(admin.ModelAdmin):
    list_display = (
        "name", "target_role", "duration_days", "price", "is_free",
        "job_requests_limit", "direct_seek_limit", "job_posts_limit", "applicant_unlocks_limit",
        "job_ad_validity_days", "max_job_applicants", "direct_seek_validity_days",
        "is_active", "order",
    )
    list_filter = ("target_role", "is_free", "is_active")
    search_fields = ("name", "badge", "features")
    list_editable = ("is_active", "order")
    list_per_page = 25

    class Media:
        js = ("admin/js/subscription_plan_role_fields.js",)

    ordering = ("order", "price")

    fieldsets = (
        ("المعلومات الأساسية", {
            "fields": ("name", "badge", "target_role", "duration_days", "price", "is_free", "is_active", "order"),
            "description": "مدة الاشتراك تُحدد لكل باقة على حدة. اختر الفئة المستهدفة بدقة (مهني/أكاديمي/محل/مؤسسة) لضمان وصول الباقة لأصحابها فقط.",
        }),
        ("حدود باقة الكوادر (المهنيين والأكاديميين)", {
            "fields": ("job_requests_limit", "direct_seek_limit"),
            "description": "حقلان مستقلان: الأول لعدد الوظائف المتاحة التي يستطيع العامل فتحها والتقديم عليها لتخصصه أو مهنته، والثاني لعدد طلبات التوظيف المباشرة التي يستطيع إنشاءها خلال فترة الباقة (0 = غير محدود).",
        }),
        ("حدود باقة المنشآت (المحلات والمؤسسات)", {
            "fields": ("job_posts_limit", "applicant_unlocks_limit"),
            "description": "كم إعلان وظيفة يحق لصاحب العمل نشره، وكم ملف كادر يحق له فتحه من دليل الكوادر (0 = غير محدود).",
        }),
        ("مدة الإعلانات والطلبات وحدود المتقدمين", {
            "fields": ("job_ad_validity_days", "max_job_applicants", "direct_seek_validity_days"),
            "description": "اترك أي حقل فارغاً لاستخدام الإعداد العام. القيمة 0 تعني: مدة دائمة أو متقدمون غير محدودين. تظهر الحقول المناسبة تلقائياً حسب الفئة المستهدفة.",
        }),
        ("مزايا الباقة", {
            "fields": ("features",),
        }),
    )


# ================= أكشنات الاشتراكات =================
@admin.action(description=" تمديد 30 يوماً للاشتراكات المحددة وتفعيلها")
def extend_subscriptions_30_days(modeladmin, request, queryset):
    from datetime import timedelta
    count = 0
    now = timezone.now()
    for sub in queryset:
        base_date = sub.end_date if sub.end_date and sub.end_date > now else now
        sub.end_date = base_date + timedelta(days=30)
        sub.status = UserSubscription.Status.ACTIVE
        sub.save()
        count += 1
    modeladmin.message_user(request, f"تم تمديد وتفعيل {count} اشتراك بنجاح لمدة 30 يوماً إضافية.")


@admin.action(description=" تفعيل كاشتراك نشط")
def mark_subscriptions_as_active(modeladmin, request, queryset):
    from datetime import timedelta
    count = 0
    now = timezone.now()
    for sub in queryset:
        sub.status = UserSubscription.Status.ACTIVE
        if not sub.end_date or sub.end_date <= now:
            sub.end_date = now + timedelta(days=30)
        sub.save()
        count += 1
    modeladmin.message_user(request, f"تم تفعيل {count} اشتراك بنجاح.")


@admin.action(description="⌛ تحويل إلى منتهي الصلاحية")
def mark_subscriptions_as_expired(modeladmin, request, queryset):
    count = 0
    for sub in queryset:
        sub.status = UserSubscription.Status.EXPIRED
        sub.save()
        count += 1
    modeladmin.message_user(request, f"تم تحويل {count} اشتراك إلى منتهي الصلاحية.")


@admin.action(description="♻️ تصفير عدادات الاستهلاك (طلبات/إعلانات/ملفات مفتوحة)")
def reset_subscription_usage(modeladmin, request, queryset):
    updated = queryset.update(job_requests_used=0, direct_seek_used=0, job_posts_used=0, applicant_unlocks_used=0)
    modeladmin.message_user(request, f"تم تصفير عدادات {updated} اشتراك بنجاح.")


@admin.action(description="📅 تمديد الاشتراك حسب مدة الباقة نفسها")
def extend_by_plan_duration(modeladmin, request, queryset):
    from datetime import timedelta

    count = 0
    now = timezone.now()
    for sub in queryset.select_related("plan"):
        days = sub.plan.duration_days if sub.plan and sub.plan.duration_days else 30
        base_date = sub.end_date if sub.end_date and sub.end_date > now else now
        sub.end_date = base_date + timedelta(days=days)
        sub.status = UserSubscription.Status.ACTIVE
        sub.save()
        count += 1
    modeladmin.message_user(request, f"تم تمديد {count} اشتراك حسب مدة باقته.")


@admin.action(description="🔄 ضبط تاريخ الانتهاء من مدة الباقة الحالية")
def set_end_date_from_plan(modeladmin, request, queryset):
    from datetime import timedelta

    count = 0
    for sub in queryset.select_related("plan"):
        if not sub.plan or not sub.plan.duration_days:
            continue
        sub.end_date = sub.start_date + timedelta(days=sub.plan.duration_days)
        sub.status = UserSubscription.Status.ACTIVE
        sub.save()
        count += 1
    modeladmin.message_user(request, f"تم ضبط تاريخ الانتهاء لعدد {count} اشتراك حسب مدة الباقة.")


@admin.action(description="✅ إعادة فتح ملفات الكوادر المفتوحة (تصفير سجل الفتح)")
def reset_directory_unlocks(modeladmin, request, queryset):
    users = list(queryset.values_list("id", flat=True))
    deleted, _ = DirectoryUnlock.objects.filter(employer_id__in=users).delete()
    modeladmin.message_user(request, f"تم تصفير سجل فتح الملفات لعدد {len(users)} حساب ({deleted} سجل).")


# تمت إزالة شاشات الاشتراكات المنفصلة (المهنيين/الأكاديميين/المحلات/المؤسسات/المستخدمين)
# وتوحيدها في شاشة إدارة اشتراكات المستخدمين الموحدة: /supermehnaty/subscriptions/


# ================= أكشنات التوثيق (فورمات جانغو الأصلية — بدون صفحات مخصصة) =================
@admin.action(description="اعتماد وتوثيق الحسابات المحددة")
def mark_users_as_verified(modeladmin, request, queryset):
    count = 0
    for u in queryset:
        u.mark_verified()
        count += 1
    modeladmin.message_user(request, f"تم اعتماد وتوثيق {count} حساب بنجاح، وحذف الصور والوثائق المرفوعة تلقائياً.")


@admin.action(description="⏳ إعادة الحسابات المحددة إلى قيد المراجعة")
def mark_users_as_pending(modeladmin, request, queryset):
    updated = queryset.update(verification_status=User.VerificationStatus.PENDING)
    modeladmin.message_user(request, f"تم تحويل {updated} حساب إلى قيد المراجعة.")


@admin.action(description="إرجاع الحسابات لتصحيح البيانات (بدون حذف)")
def mark_users_as_rejected(modeladmin, request, queryset):
    updated = queryset.update(verification_status=User.VerificationStatus.REJECTED)
    modeladmin.message_user(
        request,
        f"تم إرجاع {updated} حساب لتصحيح البيانات."
        "يمكنك فتح كل حساب وكتابة رسالة التوجيه في حقل (رسالة الدعم للمستخدم).",
    )


@admin.action(description="حظر الحساب")
def block_users_action(modeladmin, request, queryset):
    updated = queryset.update(is_blocked=True)
    modeladmin.message_user(request, f"تم حظر {updated} حساب.")


# ---------- Inlines للبروفايلات (مع إظهار الصور والوثائق للمعاينة المباشرة) ----------
class WorkerProfileInline(admin.StackedInline):
    model = WorkerProfile
    can_delete = False
    extra = 0
    fields = (
        "worker_type", "gender", "profession", "spec_main", "spec_second", "degree",
        "national_id",
        "profile_picture", "profile_picture_preview",
        "id_image", "id_image_preview",
        "cv_file", "cv_file_preview",
    )
    readonly_fields = ("profile_picture_preview", "id_image_preview", "cv_file_preview")

    @admin.display(description="معاينة الصورة الشخصية")
    def profile_picture_preview(self, obj):
        if obj and obj.profile_picture:
            return format_html(
                '<a href="{}" target="_blank" title="اضغط للتكبير">'
                '<img src="{}" style="max-height:120px;max-width:120px;border-radius:12px;border:2px solid #2563eb;object-fit:cover;box-shadow:0 4px 10px rgba(0,0,0,0.1);" />'
                '</a>',
                obj.profile_picture.url, obj.profile_picture.url
            )
        return "لا توجد صورة شخصية مرفوعة"

    @admin.display(description="معاينة صورة البطاقة")
    def id_image_preview(self, obj):
        if obj and obj.id_image:
            return format_html(
                '<a href="{}" target="_blank" title="اضغط للتكبير">'
                '<img src="{}" style="max-height:150px;max-width:240px;border-radius:8px;border:2px solid #059669;object-fit:contain;box-shadow:0 4px 10px rgba(0,0,0,0.1);" />'
                '</a>',
                obj.id_image.url, obj.id_image.url
            )
        return "لا توجد صورة بطاقة مرفوعة"

    @admin.display(description="معاينة السيرة الذاتية (CV)")
    def cv_file_preview(self, obj):
        if obj and obj.cv_file:
            return format_html(
                '<a href="{}" target="_blank" class="button" style="background:#2563eb;color:#fff;font-weight:700;padding:6px 14px;border-radius:6px;text-decoration:none;">📄 فتح واستعراض السيرة الذاتية (PDF)</a>',
                obj.cv_file.url
            )
        return "لا توجد سيرة ذاتية مرفوعة"


class ShopProfileInline(admin.StackedInline):
    model = ShopProfile
    can_delete = False
    extra = 0
    fields = (
        "shop_name", "activity", "address", "commercial_reg_no",
        "shop_image", "shop_image_preview",
        "id_image", "id_image_preview",
    )
    readonly_fields = ("shop_image_preview", "id_image_preview")

    @admin.display(description="معاينة صورة المحل")
    def shop_image_preview(self, obj):
        if obj and obj.shop_image:
            return format_html(
                '<a href="{}" target="_blank" title="اضغط للتكبير">'
                '<img src="{}" style="max-height:150px;max-width:240px;border-radius:8px;border:2px solid #2563eb;object-fit:cover;box-shadow:0 4px 10px rgba(0,0,0,0.1);" />'
                '</a>',
                obj.shop_image.url, obj.shop_image.url
            )
        return "لا توجد صورة محل مرفوعة"

    @admin.display(description="معاينة بطاقة المالك")
    def id_image_preview(self, obj):
        if obj and obj.id_image:
            return format_html(
                '<a href="{}" target="_blank" title="اضغط للتكبير">'
                '<img src="{}" style="max-height:150px;max-width:240px;border-radius:8px;border:2px solid #059669;object-fit:contain;box-shadow:0 4px 10px rgba(0,0,0,0.1);" />'
                '</a>',
                obj.id_image.url, obj.id_image.url
            )
        return "لا توجد صورة بطاقة مرفوعة"


class InstitutionProfileInline(admin.StackedInline):
    model = InstitutionProfile
    can_delete = False
    extra = 0
    fields = (
        "institution_name", "institution_type", "institution_phone", "commercial_reg_no",
        "institution_image", "institution_image_preview",
        "id_image", "id_image_preview",
    )
    readonly_fields = ("institution_image_preview", "id_image_preview")

    @admin.display(description="معاينة صورة المؤسسة")
    def institution_image_preview(self, obj):
        if obj and obj.institution_image:
            return format_html(
                '<a href="{}" target="_blank" title="اضغط للتكبير">'
                '<img src="{}" style="max-height:150px;max-width:240px;border-radius:8px;border:2px solid #7c3aed;object-fit:cover;box-shadow:0 4px 10px rgba(0,0,0,0.1);" />'
                '</a>',
                obj.institution_image.url, obj.institution_image.url
            )
        return "لا توجد صورة مؤسسة مرفوعة"

    @admin.display(description="معاينة بطاقة المسؤول")
    def id_image_preview(self, obj):
        if obj and obj.id_image:
            return format_html(
                '<a href="{}" target="_blank" title="اضغط للتكبير">'
                '<img src="{}" style="max-height:150px;max-width:240px;border-radius:8px;border:2px solid #059669;object-fit:contain;box-shadow:0 4px 10px rgba(0,0,0,0.1);" />'
                '</a>',
                obj.id_image.url, obj.id_image.url
            )
        return "لا توجد صورة بطاقة مرفوعة"


class UserSubscriptionInline(admin.TabularInline):
    model = UserSubscription
    extra = 0
    fields = (
        "plan", "status", "start_date", "end_date", "is_paid",
        "job_requests_used", "direct_seek_used", "job_posts_used", "applicant_unlocks_used", "notes",
    )
    show_change_link = False
    verbose_name = "اشتراك للمستخدم"
    verbose_name_plural = "سجل اشتراكات المستخدم (يمكن تغيير أو تفعيل باقة من هنا)"

    def formfield_for_foreignkey(self, db_field, request, **kwargs):
        if db_field.name == "plan":
            obj_id = request.resolver_match.kwargs.get("object_id") if request.resolver_match else None
            if obj_id:
                try:
                    user = User.objects.get(pk=obj_id)
                    if user.is_worker():
                        allowed = [
                            SubscriptionPlan.TargetRole.ALL,
                            SubscriptionPlan.TargetRole.WORKER,
                        ]
                        profile = getattr(user, "worker_profile", None)
                        if getattr(profile, "worker_type", None) == "academic":
                            allowed.append(SubscriptionPlan.TargetRole.ACADEMIC)
                        else:
                            allowed.append(SubscriptionPlan.TargetRole.PROFESSIONAL)
                        kwargs["queryset"] = SubscriptionPlan.objects.filter(target_role__in=allowed)
                    elif user.is_employer():
                        allowed = [
                            SubscriptionPlan.TargetRole.ALL,
                            SubscriptionPlan.TargetRole.EMPLOYER,
                        ]
                        if user.is_institution():
                            allowed.append(SubscriptionPlan.TargetRole.INSTITUTION)
                        else:
                            allowed.append(SubscriptionPlan.TargetRole.SHOP_OWNER)
                        kwargs["queryset"] = SubscriptionPlan.objects.filter(target_role__in=allowed)
                except Exception:
                    pass
        return super().formfield_for_foreignkey(db_field, request, **kwargs)


# ================= المستخدمون =================
@admin.register(User)
class UserAdmin(BaseUserAdmin):
    list_display = (
        "user_number", "username", "full_name", "role_display", "phone", "city",
        "account_entry_badge", "verification_badge", "active_plan", "plan_name", "is_active", "is_blocked", "is_staff",
    )
    list_display_links = None
    list_filter = ("verification_status", "role", "is_subscribed", "city", "is_active", "is_blocked")
    readonly_fields = ("is_subscribed", "subscription_expires_at")

    @admin.display(description="باقة نشطة", boolean=True)
    def active_plan(self, obj):
        return obj.get_active_subscription() is not None

    @admin.display(description="الباقة")
    def plan_name(self, obj):
        sub = obj.get_active_subscription()
        return sub.plan.name if sub and sub.plan else "—"

    @admin.action(description="مزامنة حالة الاشتراك")
    def resync_subscriptions(self, request, queryset):
        for user in queryset:
            user.refresh_subscription_status()

    @admin.display(description="الرقم")
    def user_number(self, obj):
        url = reverse(f"admin:{obj._meta.app_label}_{obj._meta.model_name}_change", args=[obj.pk])
        return format_html('<a href="{}" style="font-weight:700;color:#1d4ed8;">{}</a>', url, obj.pk)

    @admin.display(description="الدور")
    def role_display(self, obj):
        return obj.get_role_display()
    search_fields = ("username", "full_name", "phone", "email")
    actions = [mark_users_as_verified, mark_users_as_pending, mark_users_as_rejected, reset_directory_unlocks, block_users_action, resync_subscriptions]
    date_hierarchy = "date_joined"
    list_per_page = 30
    inlines = [WorkerProfileInline, ShopProfileInline, InstitutionProfileInline, UserSubscriptionInline]

    fieldsets = BaseUserAdmin.fieldsets + (
        ("بيانات مهنتي", {"fields": ("role", "full_name", "phone", "whatsapp", "city", "otp_delivery_method", "is_blocked")}),
        ("الرصيد والاشتراكات", {
            "fields": ("free_jobs_quota", "free_seek_quota", "free_posts_quota", "free_unlocks_quota", "free_trial_expires_at", "is_subscribed", "subscription_expires_at", "free_plan_granted", "registered_in_free_mode"),
        }),
        ("التوثيق والتحقق (فريق الدعم)", {
            "fields": (
                "verification_status",
                "verification_issue_field",
                "verification_rejection_reason",
                "verified_at",
            ),
            "description": "لاعتماد الحساب اختر (موثّق)، ولإرجاعه اختر (يحتاج تصحيح بيانات)"
                           "واكتب رسالة التوجيه للمستخدم في الحقل المخصص — ستظهر له فوراً في لوحة تحكمه.",
        }),
    )

    @admin.display(description="حالة الحساب")
    def account_entry_badge(self, obj):
        return _account_entry_badge_for(obj)

    @admin.display(description="حالة التوثيق")
    def verification_badge(self, obj):
        if obj.verification_status == User.VerificationStatus.VERIFIED:
            return badge("موثّق", bg="#059669")
        if obj.verification_status == User.VerificationStatus.REJECTED:
            return badge("يحتاج تصحيح", bg="#dc2626")
        return badge("⏳ قيد المراجعة", bg="#d97706")


def _account_entry_badge_for(obj):
    if obj.is_active and obj.last_login is not None:
        return badge("تم التحقق", bg="#059669")
    if obj.is_active:
        return badge("⏳ تحقق ولم يدخل المنصة", bg="#d97706")
    return badge("✗ لم يتم التحقق", bg="#dc2626")


def _verification_badge_for(obj):
    if obj.verification_status == User.VerificationStatus.VERIFIED:
        return badge("موثّق", bg="#059669")
    if obj.verification_status == User.VerificationStatus.REJECTED:
        return badge("يحتاج تصحيح", bg="#dc2626")
    return badge("⏳ قيد المراجعة", bg="#d97706")


def _worker_kind_display(obj):
    try:
        profile = obj.worker_profile
    except Exception:
        return "-"
    if profile.worker_type == WorkerProfile.WorkerType.ACADEMIC:
        return "أكاديمي"
    return "مهني"


# قاعدة مشتركة لإدارات الفرز (نفس فورم المستخدم الأصلية)
class _FilteredUserAdminBase(BaseUserAdmin):
    actions = [mark_users_as_verified, mark_users_as_pending, mark_users_as_rejected, reset_directory_unlocks]
    list_display_links = None
    readonly_fields = ("is_subscribed", "subscription_expires_at")
    date_hierarchy = "date_joined"
    list_per_page = 30
    inlines = [WorkerProfileInline, ShopProfileInline, InstitutionProfileInline, UserSubscriptionInline]
    fieldsets = BaseUserAdmin.fieldsets + (
        ("بيانات مهنتي", {"fields": ("role", "full_name", "phone", "whatsapp", "city", "otp_delivery_method")}),
        ("الرصيد والاشتراكات", {
            "fields": ("free_jobs_quota", "free_seek_quota", "free_posts_quota", "free_unlocks_quota", "free_trial_expires_at", "is_subscribed", "subscription_expires_at", "free_plan_granted", "registered_in_free_mode"),
        }),
        ("التوثيق والتحقق (فريق الدعم)", {
            "fields": (
                "verification_status",
                "verification_issue_field",
                "verification_rejection_reason",
                "verified_at",
            ),
            "description": "لاعتماد الحساب اختر (موثّق)، ولإلغاء التوثيق أعد الحالة إلى (قيد المراجعة)،"
                           "ولإرجاعه اختر (يحتاج تصحيح بيانات) واكتب رسالة التوجيه للمستخدم.",
        }),
    )

    @admin.display(description="الرقم")
    def user_number(self, obj):
        url = reverse(f"admin:{obj._meta.app_label}_{obj._meta.model_name}_change", args=[obj.pk])
        return format_html('<a href="{}" style="font-weight:700;color:#1d4ed8;">{}</a>', url, obj.pk)

    @admin.display(description="حالة الحساب")
    def account_entry_badge(self, obj):
        return _account_entry_badge_for(obj)

    @admin.display(description="حالة التوثيق")
    def verification_badge(self, obj):
        return _verification_badge_for(obj)


@admin.register(ShopUser)
class ShopUserAdmin(_FilteredUserAdminBase):
    """ فرز أصحاب المحلات والأنشطة التجارية."""

    list_display = ("user_number", "username", "shop_name_display", "phone", "city", "account_entry_badge", "verification_badge", "date_joined")
    list_filter = ("verification_status", "city", "is_active")
    search_fields = ("username", "full_name", "phone", "shop_profile__shop_name", "city")

    def get_queryset(self, request):
        return super().get_queryset(request).filter(role=User.Roles.SHOP_OWNER)

    @admin.display(description="اسم المحل")
    def shop_name_display(self, obj):
        try:
            return obj.shop_profile.shop_name or "—"
        except Exception:
            return "—"


@admin.register(InstitutionUser)
class InstitutionUserAdmin(_FilteredUserAdminBase):
    """ فرز المؤسسات والجهات التعليمية."""

    list_display = ("user_number", "username", "institution_name_display", "phone", "city", "account_entry_badge", "verification_badge", "date_joined")
    list_filter = ("verification_status", "city", "is_active")
    search_fields = ("username", "full_name", "phone", "institution_profile__institution_name", "city")

    def get_queryset(self, request):
        return super().get_queryset(request).filter(role=User.Roles.INSTITUTION)

    @admin.display(description="اسم المؤسسة")
    def institution_name_display(self, obj):
        try:
            return obj.institution_profile.institution_name or "—"
        except Exception:
            return "—"


@admin.register(CraftWorkerUser)
class CraftWorkerUserAdmin(_FilteredUserAdminBase):
    """ فرز العمال الحرفيين والمهنيين — شاشة مستقلة."""

    list_display = (
        "user_number", "username", "full_name", "profession_display", "phone", "city",
        "account_entry_badge", "verification_badge", "date_joined",
    )
    list_filter = ("verification_status", "city", "is_active")
    search_fields = ("username", "full_name", "phone", "city", "worker_profile__national_id")

    @admin.display(description="المهنة")
    def profession_display(self, obj):
        try:
            return str(obj.worker_profile.profession) if obj.worker_profile.profession_id else "—"
        except Exception:
            return "—"


@admin.register(AcademicWorkerUser)
class AcademicWorkerUserAdmin(_FilteredUserAdminBase):
    """ فرز المتعلمين والمعلمين — شاشة مستقلة."""

    list_display = (
        "user_number", "username", "full_name", "specialization_display", "university_display",
        "phone", "city", "account_entry_badge", "verification_badge", "date_joined",
    )
    list_filter = ("verification_status", "city", "is_active")
    search_fields = (
        "username", "full_name", "phone", "city",
        "worker_profile__spec_main__name", "worker_profile__spec_second__name", "worker_profile__university",
    )

    @admin.display(description="التخصص")
    def specialization_display(self, obj):
        try:
            names = obj.worker_profile.all_specializations()
            return "، ".join(names) if names else "—"
        except Exception:
            return "—"

    @admin.display(description="الجامعة")
    def university_display(self, obj):
        try:
            return obj.worker_profile.university or "—"
        except Exception:
            return "—"


@admin.register(PendingVerificationUser)
class PendingVerificationUserAdmin(_FilteredUserAdminBase):
    """ مركز توثيق الحسابات — مراجعة الطلبات واعتمادها أو إلغاء التوثيق."""

    list_display = (
        "user_photo_thumb", "id_image_thumb", "username", "full_name", "role", "phone", "city",
        "account_entry_badge", "verification_badge", "review_link", "date_joined",
    )
    list_filter = ("role", "city")
    search_fields = ("username", "full_name", "phone", "city")

    @admin.display(description="الصورة")
    def user_photo_thumb(self, obj):
        url = obj.avatar_url
        if url:
            return thumb(url, width=44, height=44, radius=22)
        return mark_safe('<span style="color:#94a3b8;font-size:11px;">بلا صورة</span>')

    @admin.display(description="البطاقة الشخصية")
    def id_image_thumb(self, obj):
        url = obj.id_image_url
        if url:
            return thumb(url, width=58, height=40, radius=4)
        return mark_safe('<span style="color:#ef4444;font-size:11px;font-weight:700;">غير مرفوعة</span>')

    def get_queryset(self, request):
        return (
            super().get_queryset(request)
            .filter(
                verification_status=User.VerificationStatus.PENDING,
                profile_completed=True,
            )
            .order_by("date_joined")
        )

    def get_urls(self):
        urls = super().get_urls()
        custom = [
            path(
                "<int:user_id>/review/",
                self.admin_site.admin_view(self.review_view),
                name="accounts_pendingverificationuser_review",
            ),
        ]
        return custom + urls

    @admin.display(description="مراجعة واعتماد")
    def review_link(self, obj):
        return format_html(
            '<a class="button" style="white-space:nowrap;background:#2563eb;color:#fff;font-weight:700;"'
            'href="{}">👁️ مراجعة الوثائق والاعتماد</a>',
            f"{obj.pk}/review/",
        )

    def review_view(self, request, user_id):
        target = get_object_or_404(User, pk=user_id)
        profile_data, images = self._collect_profile(target)
        if request.method == "POST":
            decision = request.POST.get("decision")
            if decision == "approve":
                target.mark_verified()
                self.message_user(request, f"تم اعتماد وتوثيق {target.username} بنجاح، وتفعيل باقته المجانية", messages.SUCCESS)
                return redirect("admin:accounts_pendingverificationuser_changelist")
            if decision == "reject":
                target.verification_status = User.VerificationStatus.REJECTED
                target.verification_issue_field = request.POST.get("issue_field", "") or target.verification_issue_field
                target.verification_rejection_reason = request.POST.get("rejection_reason", "").strip()
                target.save(update_fields=[
                    "verification_status", "verification_issue_field", "verification_rejection_reason",
                ])
                self.message_user(request, f"تم إرجاع {target.username} لتصحيح البيانات", messages.WARNING)
                return redirect("admin:accounts_pendingverificationuser_changelist")
        context = {
            **self.admin_site.each_context(request),
            "opts": self.model._meta,
            "target": target,
            "profile_data": profile_data,
            "images": images,
            "title": f"مراجعة حساب {target.username}",
        }
        return render(request, "admin/accounts/pendingverificationuser/review.html", context)

    @staticmethod
    def _collect_profile(user):
        """يجمع بيانات البروفايل والصور حسب نوع الحساب لعرضها في صفحة المراجعة."""
        rows, images = [], []

        def add(label, value):
            if value not in (None, "", []):
                rows.append((label, value))

        add("اسم المستخدم", user.username)
        add("الاسم الكامل", user.full_name)
        add("نوع الحساب", user.get_role_display())
        add("الهاتف", user.phone)
        add("المدينة", user.city)
        if hasattr(user, "worker_profile"):
            try:
                p = user.worker_profile
                add("التصنيف", _worker_kind_display(user))
                add("المهنة", str(p.profession) if p.profession_id else "")
                add("التخصص", str(p.spec_main) if p.spec_main_id else "")
                add("الجامعة", p.university)
                add("رقم البطاقة", p.national_id)
                if p.profile_picture:
                    images.append(("الصورة الشخصية", p.profile_picture.url))
                if p.id_image:
                    images.append(("صورة البطاقة الشخصية", p.id_image.url))
                if p.cv_file:
                    rows.append((
                        "السيرة الذاتية (ملف PDF)",
                        format_html(
                            '<a href="{}" target="_blank" style="display:inline-block;padding:6px 14px;background:#2563eb;color:#fff;border-radius:6px;font-weight:700;text-decoration:none;">📄 استعراض وتحميل السيرة الذاتية</a>',
                            p.cv_file.url,
                        ),
                    ))
            except Exception:
                pass
        if hasattr(user, "shop_profile"):
            try:
                p = user.shop_profile
                add("اسم المحل", p.shop_name)
                add("النشاط", p.activity_name())
                add("العنوان", p.address)
                add("السجل التجاري", p.commercial_reg_no)
                if p.shop_image:
                    images.append(("صورة المحل ", p.shop_image.url))
                if p.id_image:
                    images.append(("صورة البطاقة ", p.id_image.url))
            except Exception:
                pass
        if hasattr(user, "institution_profile"):
            try:
                p = user.institution_profile
                add("اسم المؤسسة", p.institution_name)
                add("نوع الجهة", p.type_name())
                add("هاتف المؤسسة", p.institution_phone)
                add("السجل / الترخيص", p.commercial_reg_no)
                if p.institution_image:
                    images.append(("صورة المؤسسة", p.institution_image.url))
                if p.id_image:
                    images.append(("بطاقة المسؤول", p.id_image.url))
            except Exception:
                pass
        return rows, images


# ================= بروفايل العامل =================
@admin.register(WorkerProfile)
class WorkerProfileAdmin(admin.ModelAdmin):
    list_display = (
        "user", "worker_type", "profile_picture_preview", "id_image_preview",
        "gender", "profession", "national_id", "cv_file_link",
    )
    list_filter = ("worker_type", "gender", ProfessionCountFilter, "is_studying", "graduation_year")
    search_fields = ("user__username", "user__full_name", "national_id", "user__phone")
    raw_id_fields = ("user", "profession", "spec_main")
    readonly_fields = ("profile_picture_preview", "id_image_preview", "cv_file_preview")
    list_per_page = 30

    @admin.display(description="الصورة")
    def profile_picture_preview(self, obj):
        if obj and obj.profile_picture:
            return thumb(obj.profile_picture.url, width=40, height=40, radius=20)
        return "-"

    @admin.display(description="البطاقة")
    def id_image_preview(self, obj):
        if obj and obj.id_image:
            return thumb(obj.id_image.url, width=58, height=40, radius=4)
        return "-"

    @admin.display(description="السيرة الذاتية")
    def cv_file_link(self, obj):
        if obj and obj.cv_file:
            return format_html('<a href="{}" target="_blank" style="color:#2563eb;font-weight:700;">📄 فتح CV</a>', obj.cv_file.url)
        return "-"

    @admin.display(description="استعراض السيرة الذاتية (CV)")
    def cv_file_preview(self, obj):
        if obj and obj.cv_file:
            return format_html(
                '<a href="{}" target="_blank" class="button" style="background:#2563eb;color:#fff;">📄 فتح واستعراض السيرة الذاتية (PDF)</a>',
                obj.cv_file.url,
            )
        return "لا توجد سيرة ذاتية مرفوعة"


class _RoleLinkInlineMixin:
    extra = 0
    fields = ("role", "default_role_name", "custom_name", "role_track_badge", "role_is_active")
    readonly_fields = ("role", "default_role_name", "role_track_badge", "role_is_active")

    def has_add_permission(self, request, obj=None):
        return False

    @admin.display(description="الاسم الافتراضي")
    def default_role_name(self, obj):
        if obj and obj.role_id and obj.role:
            return obj.role.name
        return "—"

    @admin.display(description="المسار")
    def role_track_badge(self, obj):
        if obj and obj.role_id and obj.role:
            if obj.role.is_academic:
                return "أكاديمي (تدريسي)" if obj.role.is_teaching else "أكاديمي"
            return "مهني"
        return "—"

    @admin.display(description="مفعّلة", boolean=True)
    def role_is_active(self, obj):
        if obj and obj.role_id and obj.role:
            return obj.role.is_active
        return False


class ActivityRoleActivityLinkInline(_RoleLinkInlineMixin, admin.TabularInline):
    model = ActivityRoleActivityLink
    verbose_name = "وظيفة فرعية مرتبطة بالنشاط"
    verbose_name_plural = "الوظائف الفرعية المرتبطة بهذا النشاط (تعديل الاسم هنا يخص هذا النشاط فقط)"


class ActivityRoleShopLinkInline(_RoleLinkInlineMixin, admin.TabularInline):
    model = ActivityRoleShopLink
    verbose_name = "وظيفة فرعية مرتبطة بالمحل"
    verbose_name_plural = "الوظائف الفرعية المرتبطة بهذا المحل (تعديل الاسم هنا يخص هذا المحل فقط)"


class ActivityRoleInstitutionTypeLinkInline(_RoleLinkInlineMixin, admin.TabularInline):
    model = ActivityRoleInstitutionTypeLink
    verbose_name = "وظيفة فرعية لنوع المؤسسة"
    verbose_name_plural = "الوظائف الفرعية المرتبطة بنوع المؤسسة (تعديل الاسم هنا يخص هذا النوع فقط)"


class ActivityRoleInstitutionLinkInline(_RoleLinkInlineMixin, admin.TabularInline):
    model = ActivityRoleInstitutionLink
    verbose_name = "وظيفة فرعية مرتبطة بالمؤسسة"
    verbose_name_plural = "الوظائف الفرعية المرتبطة بهذه المؤسسة (تعديل الاسم هنا يخص هذه المؤسسة فقط)"


# ================= بروفايل المحل =================
@admin.register(ShopProfile)
class ShopProfileAdmin(admin.ModelAdmin):
    list_display = ("shop_name", "user", "shop_image_preview", "id_image_preview", "activity", "commercial_reg_no")
    list_filter = ("activity",)
    search_fields = ("shop_name", "user__username", "user__phone", "commercial_reg_no")
    raw_id_fields = ("user", "activity")
    readonly_fields = ("shop_image_preview", "id_image_preview", "all_roles_for_shop")
    inlines = [ActivityRoleShopLinkInline]
    list_per_page = 30

    @admin.display(description="كل الوظائف الفرعية الظاهرة في حساب المحل")
    def all_roles_for_shop(self, obj):
        if not obj or not obj.pk:
            return "—"
        roles = list(obj.get_activity_roles())
        if not roles:
            return "لا توجد وظائف فرعية مرتبطة حالياً."
        ActivityRole.attach_display_names(roles, shop=obj)
        items = format_html_join(
            "",
            "<span style='display:inline-block;margin:2px 4px;padding:3px 9px;border-radius:12px;"
            "background:#f1f5f9;border:1px solid #cbd5e1;font-size:12px;'>"
            "{} {}{}</span>",
            (
                (
                    r.icon,
                    r.display_name,
                    format_html(" <small style='color:#64748b'>(الافتراضي: {})</small>", r.name)
                    if r.display_name != r.name
                    else "",
                )
                for r in roles
            ),
        )
        return items

    @admin.display(description="صورة المحل")
    def shop_image_preview(self, obj):
        if obj and obj.shop_image:
            return thumb(obj.shop_image.url, width=58, height=44, radius=6)
        return "-"

    @admin.display(description="البطاقة")
    def id_image_preview(self, obj):
        if obj and obj.id_image:
            return thumb(obj.id_image.url, width=58, height=40, radius=4)
        return "-"


# ================= المهن والتخصصات والأنشطة =================
class ProfessionInline(admin.TabularInline):
    model = Profession
    extra = 1
    fields = ("name", "icon", "is_active", "is_any_job")
    show_change_link = False
    verbose_name = "مهنة تابعة لهذه الفئة"
    verbose_name_plural = "المهن التابعة لهذه الفئة"


@admin.register(ProfessionCategory)
class ProfessionCategoryAdmin(admin.ModelAdmin):
    list_display = ("name", "professions_count", "is_active")
    search_fields = ("name",)
    inlines = [ProfessionInline]

    @admin.display(description="عدد المهن")
    def professions_count(self, obj):
        count = obj.professions.count()
        return f"{count} مهنة" if count else "—"


@admin.register(Profession)
class ProfessionAdmin(admin.ModelAdmin):
    list_display = ("name", "category", "icon", "is_active", "code")
    list_filter = ("category", "is_active")
    search_fields = ("name", "code", "category__name")
    list_editable = ("is_active",)
    ordering = ("category__name", "name")
    fieldsets = (
        ("البيانات الأساسية", {
            "fields": ("name", "category", "icon", "code", "is_active"),
        }),
    )

class SkillInline(admin.TabularInline):
    model = Skill
    extra = 1
    fields = ("name", "icon", "is_active")


class SpecializationInline(admin.TabularInline):
    model = Specialization
    extra = 1
    fields = ("name", "code", "icon", "is_active")
    show_change_link = False


@admin.register(College)
class CollegeAdmin(admin.ModelAdmin):
    list_display = ("name", "specializations_count", "is_active")
    search_fields = ("name",)
    inlines = [SpecializationInline]

    @admin.display(description="عدد التخصصات")
    def specializations_count(self, obj):
        count = obj.specializations.count()
        return f"{count} تخصص" if count else "—"


@admin.register(Specialization)
class SpecializationAdmin(admin.ModelAdmin):
    list_display = ("name", "college", "code", "icon", "is_active")
    list_filter = ("college", "is_active")
    search_fields = ("name", "code", "college__name")
    list_editable = ("is_active",)
    ordering = ("college__name", "name")


class SkillOptionInline(admin.TabularInline):
    """خيارات المهارة — كل خيار يُعدّ مهنة فرعية مستقلة."""
    model = SkillOption
    extra = 1
    fields = ("order", "icon", "label")
    verbose_name = "خيار / مهنة فرعية"
    verbose_name_plural = "الاختيارات (كل خيار = مهنة فرعية)"


class GroupedCollapsibleSelectMultiple(forms.CheckboxSelectMultiple):
    """أداة اختيار متعدد مجمعة حسب الفئة وقابلة للطي والبحث داخل لوحة تحكم جانغو."""

    template_name = "admin/widgets/grouped_m2m.html"

    def __init__(self, group_fn, label_fn=None, tag_fn=None, track_fn=None, expand_single=True, attrs=None):
        super().__init__(attrs=attrs)
        self.group_fn = group_fn
        self.label_fn = label_fn or (lambda obj: str(obj))
        self.tag_fn = tag_fn
        self.track_fn = track_fn
        self.expand_single = expand_single

    def get_context(self, name, value, attrs):
        context = super().get_context(name, value, attrs)
        selected_ids = {str(v) for v in value} if value else set()
        queryset = getattr(self.choices, "queryset", None)
        grouped = {}
        tags = []
        seen_tags = set()

        if queryset is not None:
            for obj in queryset:
                group_name = (self.group_fn(obj) or "بدون تصنيف").strip()
                tag_name = (self.tag_fn(obj) or "").strip() if self.tag_fn else ""
                if tag_name and tag_name not in seen_tags:
                    seen_tags.add(tag_name)
                    tags.append(tag_name)
                if group_name not in grouped:
                    grouped[group_name] = {"name": group_name, "tag": tag_name, "items": [], "selected_count": 0}
                is_sel = str(obj.pk) in selected_ids
                if is_sel:
                    grouped[group_name]["selected_count"] += 1
                grouped[group_name]["items"].append({
                    "value": obj.pk,
                    "label": self.label_fn(obj),
                    "selected": is_sel,
                    "track": self.track_fn(obj) if self.track_fn else "",
                })

        groups = list(grouped.values())
        auto_expand = self.expand_single and len(groups) == 1
        for grp in groups:
            grp["expanded"] = auto_expand or grp["selected_count"] > 0

        context["widget"]["groups"] = groups
        context["widget"]["filter_tags"] = sorted(tags)
        context["widget"]["total_selected"] = len(selected_ids)
        return context

    def render(self, name, value, attrs=None, renderer=None):
        from django.template.loader import render_to_string

        context = self.get_context(name, value, attrs)
        return mark_safe(render_to_string(self.template_name, context))


def _grouped_m2m_field(db_field, field):
    """عرض حقول الربط المتعدد كمجموعات قابلة للطي والفلترة حسب الفئة/الكلية/النشاط."""
    if field is None:
        return field
    name = db_field.name
    if name == "activity_categories":
        field.help_text = ""
        field.queryset = field.queryset.order_by("name")
        field.widget = GroupedCollapsibleSelectMultiple(
            group_fn=lambda obj: "فئات الأنشطة التجارية",
            label_fn=lambda obj: obj.name,
        )
    elif name == "activities":
        field.help_text = ""
        field.queryset = field.queryset.select_related("category").order_by("category__name", "name")
        field.widget = GroupedCollapsibleSelectMultiple(
            group_fn=lambda obj: obj.category.name if obj.category_id else "بدون فئة",
            label_fn=lambda obj: f"{obj.icon} {obj.name}".strip() if obj.icon else obj.name,
        )
    elif name == "specializations":
        field.help_text = ""
        field.queryset = field.queryset.select_related("college").order_by("college__name", "name")
        field.widget = GroupedCollapsibleSelectMultiple(
            group_fn=lambda obj: obj.college.name if obj.college_id else "بدون كلية",
            label_fn=lambda obj: f"{obj.icon} {obj.name}".strip() if obj.icon else obj.name,
        )
    elif name == "professions":
        field.help_text = ""
        field.queryset = field.queryset.select_related("category").order_by("category__name", "name")
        field.widget = GroupedCollapsibleSelectMultiple(
            group_fn=lambda obj: obj.category.name if obj.category_id else "بدون فئة",
            label_fn=lambda obj: f"{obj.icon} {obj.name}".strip() if obj.icon else obj.name,
        )
    elif name == "shops":
        field.help_text = ""
        field.queryset = field.queryset.select_related("activity", "activity__category").order_by("activity__name", "shop_name")
        field.widget = GroupedCollapsibleSelectMultiple(
            group_fn=lambda obj: obj.activity.name if obj.activity_id else "بدون نشاط",
            label_fn=lambda obj: obj.shop_name,
            tag_fn=lambda obj: obj.activity.category.name if (obj.activity_id and obj.activity.category_id) else "",
        )
    elif name == "institution_types":
        field.help_text = ""
        field.queryset = field.queryset.order_by("name")
        field.widget = GroupedCollapsibleSelectMultiple(
            group_fn=lambda obj: "أنواع المؤسسات التعليمية",
            label_fn=lambda obj: f"{obj.icon} {obj.name}".strip() if obj.icon else obj.name,
        )
    elif name == "institutions":
        field.help_text = ""
        field.queryset = field.queryset.select_related("institution_type").order_by("institution_type__name", "institution_name")
        field.widget = GroupedCollapsibleSelectMultiple(
            group_fn=lambda obj: obj.institution_type.name if obj.institution_type_id else "بدون نوع",
            label_fn=lambda obj: obj.institution_name,
        )
    elif name == "skills":
        field.help_text = ""
        field.queryset = field.queryset.prefetch_related("specializations", "professions").order_by("name")
        def _skill_group(obj):
            specs = list(obj.specializations.all()[:1])
            profs = list(obj.professions.all()[:1])
            if profs and specs:
                return f"مهنة: {profs[0].name} / تخصص: {specs[0].name}"
            if profs:
                return f"مهنة: {profs[0].name}"
            if specs:
                return f"تخصص: {specs[0].name}"
            return "مهارات عامة"
        def _skill_track(obj):
            has_p = bool(list(obj.professions.all()[:1]))
            has_s = bool(list(obj.specializations.all()[:1]))
            if has_p and has_s:
                return "both"
            if has_p:
                return "prof"
            if has_s:
                return "acad"
            return "general"
        field.widget = GroupedCollapsibleSelectMultiple(
            group_fn=_skill_group,
            label_fn=lambda obj: f"{obj.icon} {obj.name}".strip() if obj.icon else obj.name,
            track_fn=_skill_track,
        )
    elif name == "skill_options":
        field.help_text = ""
        field.queryset = field.queryset.select_related("skill").prefetch_related("skill__professions", "skill__specializations").order_by("skill__name", "order", "label")
        def _opt_track(obj):
            if not obj.skill_id:
                return "general"
            has_p = bool(list(obj.skill.professions.all()[:1]))
            has_s = bool(list(obj.skill.specializations.all()[:1]))
            if has_p and has_s:
                return "both"
            if has_p:
                return "prof"
            if has_s:
                return "acad"
            return "general"
        field.widget = GroupedCollapsibleSelectMultiple(
            group_fn=lambda obj: obj.skill.name if obj.skill_id else "بدون مهارة",
            label_fn=lambda obj: f"{obj.icon} {obj.label}".strip() if obj.icon else obj.label,
            track_fn=_opt_track,
        )
    return field


@admin.register(Skill)
class SkillAdmin(admin.ModelAdmin):
    list_display  = ("name", "code", "icon", "question_short", "is_active")
    list_filter   = ("is_active", "specializations__college", "specializations", "professions__category", "professions")
    search_fields = ("name", "code", "question")
    list_editable = ("is_active",)
    inlines = [SkillOptionInline]

    def formfield_for_manytomany(self, db_field, request, **kwargs):
        return _grouped_m2m_field(db_field, super().formfield_for_manytomany(db_field, request, **kwargs))

    def save_related(self, request, form, formsets, change):
        super().save_related(request, form, formsets, change)
        form.instance.sync_option_skills()
    fieldsets = (
        ("المعلومات الأساسية", {
            "fields": ("name", "code", "icon", "is_active"),
        }),
        ("نمط العرض والصفحة", {
            "fields": ("display_mode", "page_index"),
            "description": (
                "• <b>عادي</b>: chip يمكن تحديده مباشرة.<br>"
                "• <b>سؤال مع اختيارات</b>: يظهر سؤال للمستخدم والاختيارات بالأسفل — أضف الاختيارات في قسم 'الاختيارات' أدناه.<br>"
                "• <b>منفردة</b>: تُعرض في شاشة (صفحة) خاصة بها وحدها.<br>"
                "• <b>رقم الصفحة</b>: يحدد في أي صفحة تظهر المهارة (1 = الصفحة الأولى، 2 = الثانية...)."
            ),
        }),
        ("السؤال والخيارات النصية (للعرض فقط)", {
            "fields": ("question", "options"),
            "classes": ("collapse",),
            "description": "خيارات نصية بسيطة للعرض بدون ربط. للاختيارات التفاعلية استخدم قسم الاختيارات أدناه.",
        }),
        ("الارتباطات", {
            "fields": ("specializations", "professions"),
        }),
    )

    @admin.display(description="السؤال")
    def question_short(self, obj):
        if obj.question:
            return obj.question[:60] + ("…" if len(obj.question) > 60 else "")
        return "—"


class ActivityRoleInline(admin.TabularInline):
    model = ActivityRole
    extra = 1
    fields = ("name", "icon", "is_academic", "is_teaching", "is_active", "description")


class InstitutionRoleInline(admin.TabularInline):
    """الوظائف الفرعية لنوع المؤسسة — تُعرّف هنا مباشرة (معلم، محاسب، حارس...)."""

    model = ActivityRole
    fk_name = "institution_type"
    extra = 1
    fields = ("name", "icon", "is_academic", "is_teaching", "is_active", "description")
    verbose_name = "وظيفة فرعية لنوع المؤسسة"
    verbose_name_plural = "الوظائف الفرعية لنوع المؤسسة (التدريس / عمل عادي)"


class ShopActivityInline(admin.TabularInline):
    model = ShopActivity
    extra = 1
    fields = ("name", "icon", "is_active")
    show_change_link = False
    verbose_name = "نشاط تجاري تابع لهذه الفئة"
    verbose_name_plural = "الأنشطة التجارية التابعة لهذه الفئة"


@admin.register(ShopActivityCategory)
class ShopActivityCategoryAdmin(admin.ModelAdmin):
    list_display = ("name", "activities_count", "roles_count", "is_active")
    search_fields = ("name",)
    inlines = [ShopActivityInline]

    @admin.display(description="عدد الأنشطة")
    def activities_count(self, obj):
        count = obj.activities.count()
        return f"{count} نشاط" if count else "—"

    @admin.display(description="الوظائف الفرعية")
    def roles_count(self, obj):
        from django.db.models import Q

        act_ids = list(obj.activities.values_list("pk", flat=True))
        q = Q(activity_categories=obj)
        if act_ids:
            q |= Q(activity_id__in=act_ids) | Q(activities__id__in=act_ids) | Q(shops__activity_id__in=act_ids)
        count = ActivityRole.objects.filter(q, is_active=True).distinct().count()
        return f"{count} وظيفة" if count else "—"


@admin.register(ShopActivity)
class ShopActivityAdmin(admin.ModelAdmin):
    list_display = ("name", "category", "icon", "roles_count", "is_active", "created_at")
    list_filter = ("category", "is_active",)
    search_fields = ("name", "description", "category__name")
    ordering = ("category__name", "name")
    inlines = [ActivityRoleActivityLinkInline]

    @admin.display(description="الوظائف الفرعية")
    def roles_count(self, obj):
        return obj.all_active_roles().count()


@admin.register(ActivityRole)
class ActivityRoleAdmin(admin.ModelAdmin):
    change_form_template = "admin/accounts/activityrole/change_form.html"
    change_list_template = "admin/accounts/activityrole/change_list.html"
    list_display = ("name", "owner_display", "link_status_badge", "is_academic_badge", "is_active", "created_at")
    list_filter = ("activity_categories", "activities", "institution_types", "is_academic", "is_teaching", "is_active")
    search_fields = ("name", "activity__name", "activities__name", "activity_categories__name", "institution_type__name", "institution_types__name", "description")
    list_editable = ("is_active",)
    exclude = ("activity", "institution_type")
    readonly_fields = ("linked_summary",)

    def get_fieldsets(self, request, obj=None):
        fieldsets = [
            ("البيانات الأساسية للوظيفة الفرعية", {
                "fields": ("is_academic", "is_teaching", "name", "icon", "description", "is_active"),
            }),
        ]
        if obj is not None:
            fieldsets.append(("ملخص الارتباطات الحالية", {
                "fields": ("linked_summary",),
            }))
        fieldsets.extend([
            ("المهن المرتبطة (للمسار المهني)", {
                "fields": ("professions",),
                "classes": ("track-professional-only",),
            }),
            ("التخصصات الأكاديمية المرتبطة (للمسار الأكاديمي)", {
                "fields": ("specializations",),
                "classes": ("track-academic-only",),
            }),
            ("المهارات المرتبطة", {
                "fields": ("skills", "skill_options"),
            }),
            ("الأنشطة التجارية والمحلات", {
                "fields": ("activity_categories", "activities", "shops"),
            }),
            ("المؤسسات والجهات التعليمية", {
                "fields": ("institution_types", "institutions"),
            }),
            ("ربط مفرد إضافي (اختياري)", {
                "fields": ("profession", "specialization", "skill"),
                "classes": ("collapse",),
            }),
        ])
        return fieldsets

    @admin.display(description="كل العناصر المرتبطة حالياً")
    def linked_summary(self, obj):
        if not obj or not obj.pk:
            return "—"
        sections = []
        if obj.is_academic:
            specs = [s.name for s in obj.linked_specialization_objs()]
            if specs:
                sections.append(("التخصصات", specs, "#1d4ed8"))
        else:
            profs = [p.name for p in obj.linked_profession_objs()]
            if profs:
                sections.append(("المهن", profs, "#b45309"))

        itypes = [it.name for it in obj.institution_types.all()]
        if obj.institution_type_id and obj.institution_type and obj.institution_type.name not in itypes:
            itypes.insert(0, obj.institution_type.name)
        if itypes:
            sections.append(("أنواع المؤسسات", itypes, "#0f766e"))
        insts = [i.institution_name for i in obj.institutions.all()]
        if insts:
            sections.append(("المؤسسات", insts, "#0369a1"))

        cats = [c.name for c in obj.activity_categories.all()]
        if cats:
            sections.append(("فئات الأنشطة", cats, "#7c3aed"))
        acts = [a.name for a in obj.activities.all()]
        if obj.activity_id and obj.activity and obj.activity.name not in acts:
            acts.insert(0, obj.activity.name)
        if acts:
            sections.append(("الأنشطة", acts, "#047857"))
        shops = [s.shop_name for s in obj.shops.all()]
        if shops:
            sections.append(("المحلات", shops, "#4338ca"))
        skills = [s.name for s in obj.linked_skill_objs()]
        if skills:
            sections.append(("المهارات", skills, "#475569"))

        if not sections:
            return "لا توجد ارتباطات محددة بعد — اختر من القوائم بالأسفل ثم احفظ."
        html_parts = format_html_join(
            "",
            "<div style='margin-bottom:6px;'><strong>{}:</strong> {}</div>",
            (
                (
                    title,
                    format_html_join(
                        "",
                        "<span style='display:inline-block;margin:2px 3px;padding:2px 8px;border-radius:999px;"
                        "background:{};color:#fff;font-size:11.5px;font-weight:600;'>{}</span>",
                        ((color, item) for item in items),
                    ),
                )
                for title, items, color in sections
            ),
        )
        return html_parts

    def formfield_for_manytomany(self, db_field, request, **kwargs):
        return _grouped_m2m_field(db_field, super().formfield_for_manytomany(db_field, request, **kwargs))

    def get_queryset(self, request):
        return (
            super()
            .get_queryset(request)
            .select_related("profession", "specialization")
            .prefetch_related("professions", "specializations")
        )

    @admin.display(description="الارتباط بالمهن/التخصصات")
    def link_status_badge(self, obj):
        profs = obj.linked_profession_objs()
        specs = obj.linked_specialization_objs()
        if profs and specs:
            return badge(f"مرتبط ({len(profs)} مهنة، {len(specs)} تخصص)", bg="#047857")
        if specs:
            label = f"مرتبط ({len(specs)} تخصص)" if len(specs) > 1 else f"مرتبط: {specs[0].name}"
            return badge(label, bg="#047857")
        if profs:
            label = f"مرتبط ({len(profs)} مهنة)" if len(profs) > 1 else f"مرتبط: {profs[0].name}"
            return badge(label, bg="#047857")
        return badge("غير مرتبط", bg="#b91c1c")

    @admin.display(description="الجهة التابعة لها")
    def owner_display(self, obj):
        return obj.owner_name()

    @admin.display(description="الفئة المستهدفة")
    def is_academic_badge(self, obj):
        if obj.is_academic:
            return badge("أكاديمي", bg="#1d4ed8")
        return badge("مهني", bg="#b45309")

    def changelist_view(self, request, extra_context=None):
        def _build_track_url(is_academic_val):
            params = request.GET.copy()
            params.pop("p", None)
            if is_academic_val is None:
                params.pop("is_academic__exact", None)
            else:
                params["is_academic__exact"] = is_academic_val
            qs = params.urlencode()
            return f"?{qs}" if qs else "?"

        current = request.GET.get("is_academic__exact")
        if current == "0":
            active = "prof"
        elif current == "1":
            active = "acad"
        else:
            active = "all"

        prof_count = ActivityRole.objects.filter(is_academic=False).count()
        acad_count = ActivityRole.objects.filter(is_academic=True).count()

        extra_context = extra_context or {}
        extra_context.update({
            "track_filter_active": active,
            "track_url_all": _build_track_url(None),
            "track_url_prof": _build_track_url("0"),
            "track_url_acad": _build_track_url("1"),
            "track_count_all": prof_count + acad_count,
            "track_count_prof": prof_count,
            "track_count_acad": acad_count,
        })
        return super().changelist_view(request, extra_context=extra_context)


@admin.register(InstitutionType)
class InstitutionTypeAdmin(admin.ModelAdmin):
    list_display = ("name", "icon", "roles_count", "is_active", "created_at")
    list_filter = ("is_active",)
    search_fields = ("name",)
    list_editable = ("is_active",)
    inlines = [ActivityRoleInstitutionTypeLinkInline]

    @admin.display(description="الوظائف الفرعية")
    def roles_count(self, obj):
        return obj.all_active_roles().count()


@admin.register(DirectoryUnlock)
class DirectoryUnlockAdmin(admin.ModelAdmin):
    """سجل ملفات الكوادر التي فتحها أصحاب العمل — لمراقبة الاستهلاك وإعادة الفتح."""

    list_display = ("employer", "worker", "created_at")
    list_filter = ("created_at",)
    search_fields = (
        "employer__username", "employer__full_name", "employer__shop_profile__shop_name",
        "employer__institution_profile__institution_name",
        "worker__username", "worker__full_name", "worker__phone",
    )
    date_hierarchy = "created_at"
    list_per_page = 40

    def has_add_permission(self, request):
        return False


@admin.register(InstitutionProfile)
class InstitutionProfileAdmin(admin.ModelAdmin):
    list_display = (
        "institution_name", "user", "institution_image_preview", "id_image_preview",
        "institution_type", "institution_phone",
    )
    list_filter = ("institution_type",)
    search_fields = ("institution_name", "user__username", "user__phone", "institution_phone")
    raw_id_fields = ("user", "institution_type")
    readonly_fields = ("institution_image_preview", "id_image_preview", "all_roles_for_institution")
    inlines = [ActivityRoleInstitutionLinkInline]
    list_per_page = 30

    @admin.display(description="كل الوظائف الفرعية الظاهرة في حساب المؤسسة")
    def all_roles_for_institution(self, obj):
        if not obj or not obj.pk:
            return "—"
        roles = list(obj.get_activity_roles())
        if not roles:
            return "لا توجد وظائف فرعية مرتبطة حالياً."
        ActivityRole.attach_display_names(roles, institution=obj)
        items = format_html_join(
            "",
            "<span style='display:inline-block;margin:2px 4px;padding:3px 9px;border-radius:12px;"
            "background:#f1f5f9;border:1px solid #cbd5e1;font-size:12px;'>"
            "{} {}{}</span>",
            (
                (
                    r.icon,
                    r.display_name,
                    format_html(" <small style='color:#64748b'>(الافتراضي: {})</small>", r.name)
                    if r.display_name != r.name
                    else "",
                )
                for r in roles
            ),
        )
        return items

    @admin.display(description="صورة المؤسسة")
    def institution_image_preview(self, obj):
        if obj and obj.institution_image:
            return thumb(obj.institution_image.url, width=58, height=44, radius=6)
        return "-"

    @admin.display(description="بطاقة المسؤول")
    def id_image_preview(self, obj):
        if obj and obj.id_image:
            return thumb(obj.id_image.url, width=58, height=40, radius=4)
        return "-"


@admin.register(PlatformDiscoverySource)
class PlatformDiscoverySourceAdmin(admin.ModelAdmin):
    list_display = ("icon_display", "name", "order", "is_active", "users_count", "created_at")
    list_editable = ("order", "is_active")
    search_fields = ("name",)
    list_filter = ("is_active",)
    ordering = ("order", "id")

    @admin.display(description="الأيقونة")
    def icon_display(self, obj):
        return obj.icon or "🌐"

    @admin.display(description="عدد المستخدمين المسجلين")
    def users_count(self, obj):
        count = obj.users.count()
        return format_html(
            '<a href="/supermehnaty/discovery-stats/" style="font-weight:700; color:#0f766e;">{} مستخدم 📊</a>',
            count
        )


@admin.register(ReferralRecord)
class ReferralRecordAdmin(admin.ModelAdmin):
    list_display = (
        "referrer_phone", "referrer_name", "referred_user_link",
        "counter_status_badge", "reward_status_badge", "reward_notes", "created_at"
    )
    list_filter = ("is_counter_reset", "reward_granted", "created_at")
    search_fields = (
        "referrer_phone", "referrer_name", "referred_user__username",
        "referred_user__full_name", "referred_user__phone"
    )
    date_hierarchy = "created_at"
    list_per_page = 40
    actions = ["reset_counter_action", "mark_rewarded_action"]

    @admin.display(description="المستخدم المسجل")
    def referred_user_link(self, obj):
        u = obj.referred_user
        role_label = u.get_role_display()
        return format_html(
            '<strong>{}</strong> <span style="color:#64748b; font-size:0.85rem;">({})</span>',
            u.display_name, role_label
        )

    @admin.display(description="حالة العداد")
    def counter_status_badge(self, obj):
        if obj.is_counter_reset:
            return badge("تم التصفير / احتسبت المكافأة", bg="#64748b")
        return badge("عداد نشط", bg="#059669")

    @admin.display(description="تسليم الجائزة")
    def reward_status_badge(self, obj):
        if obj.reward_granted:
            return badge("تم تسليم الجائزة", bg="#2563eb")
        return badge("قيد الانتظار", bg="#d97706")

    @admin.action(description="تهيئة العداد وتسليم الجائزة للسجلات المحددة")
    def reset_counter_action(self, request, queryset):
        cnt = queryset.filter(is_counter_reset=False).update(
            is_counter_reset=True,
            reward_granted=True,
            reward_granted_at=timezone.now(),
            reward_notes="تمت التهيئة بواسطة الإدارة",
        )
        self.message_user(request, f"تمت تهيئة العداد لـ {cnt} سجل بنجاح.")

    @admin.action(description="تحديد السجلات المحددة كـ (تم تسليم الجائزة)")
    def mark_rewarded_action(self, request, queryset):
        cnt = queryset.update(reward_granted=True, reward_granted_at=timezone.now())
        self.message_user(request, f"تم تحديث {cnt} سجل كـ تم تسليم الجائزة.")


from django.contrib import admin
from .models import HelpText
admin.site.register(HelpText)


@admin.register(ActivityRoleRequest)
class ActivityRoleRequestAdmin(admin.ModelAdmin):
    list_display = (
        "name", "status_badge", "request_type", "user", "entity_name",
        "activity_or_type", "created_at",
    )
    list_filter = ("status", "created_at")
    search_fields = (
        "name", "description",
        "user__username", "user__first_name", "user__last_name",
        "shop__shop_name", "institution__institution_name",
        "activity__name", "institution_type__name",
    )
    readonly_fields = ("user", "shop", "institution", "activity", "institution_type", "created_at", "updated_at", "created_role")
    ordering = ("-created_at",)
    list_per_page = 30
    date_hierarchy = "created_at"

    @admin.display(description="الحالة")
    def status_badge(self, obj):
        colors = {
            "pending":  ("#d97706", "#fef3c7"),
            "approved": ("#059669", "#d1fae5"),
            "rejected": ("#dc2626", "#fee2e2"),
        }
        c, bg = colors.get(obj.status, ("#64748b", "#f1f5f9"))
        return format_html(
            '<span style="color:{};background:{};padding:.2rem .6rem;border-radius:20px;font-weight:700;font-size:.8rem;">{}</span>',
            c, bg, obj.get_status_display(),
        )

    @admin.display(description="النوع")
    def request_type(self, obj):
        if obj.shop:
            return mark_safe('<span style="color:#1d4ed8;">🏪 محل</span>')
        return mark_safe('<span style="color:#7c3aed;">🏛️ مؤسسة</span>')

    @admin.display(description="الجهة")
    def entity_name(self, obj):
        if obj.shop:
            return obj.shop.shop_name
        if obj.institution:
            return obj.institution.institution_name
        return "—"

    @admin.display(description="النشاط / النوع")
    def activity_or_type(self, obj):
        if obj.activity:
            return obj.activity.name
        if obj.institution_type:
            return obj.institution_type.name
        return "—"


# ================= إدارة الإشعارات والتنبيهات الموجهة =================
@admin.register(Notification)
class NotificationAdmin(admin.ModelAdmin):
    """إرسال الإشعارات والتنبيهات الموجهة لفئات أو مستخدمين محددين."""

    list_display = (
        "title",
        "type_badge",
        "target_group_badge",
        "recipients_count",
        "read_count",
        "created_by",
        "created_at",
    )
    list_filter = ("notification_type", "target_group", "created_at")
    search_fields = ("title", "message")
    filter_horizontal = ("specific_users",)
    date_hierarchy = "created_at"
    list_per_page = 25

    fieldsets = (
        ("محتوى الإشعار", {
            "fields": ("title", "message", "notification_type", "link"),
            "description": "اكتب عنوان الإشعار ونصه، ورابط التوجيه (اختياري مثل /jobs/ أو صفحة الباقات).",
        }),
        ("الفئة المستهدفة واستلام الإشعار", {
            "fields": ("target_group", "specific_users"),
            "description": (
                "اختر الفئة المستهدفة: (الجميع، المهنيين، الأكاديميين، المحلات، المؤسسات،). "
                "سيتم إنشاء وتوزيع الإشعار على كافة المستخدمين التابعين للفئة فور الحفظ."
            ),
        }),
    )

    @admin.display(description="النوع")
    def type_badge(self, obj):
        colors = {
            Notification.NotificationType.INFO: ("معلومات", "#2563eb"),
            Notification.NotificationType.SUCCESS: ("نجاح", "#059669"),
            Notification.NotificationType.WARNING: ("تنبيه", "#d97706"),
            Notification.NotificationType.URGENT: ("عاجل", "#dc2626"),
        }
        lbl, col = colors.get(obj.notification_type, (obj.get_notification_type_display(), "#64748b"))
        return badge(lbl, bg=col)

    @admin.display(description="الفئة المستهدفة")
    def target_group_badge(self, obj):
        group_colors = {
            Notification.TargetGroup.ALL: ("الجميع", "#0f172a"),
            Notification.TargetGroup.PROFESSIONAL: ("المهنيين", "#0284c7"),
            Notification.TargetGroup.ACADEMIC: ("الأكاديميين", "#7c3aed"),
            Notification.TargetGroup.SHOP_OWNER: ("المحلات", "#ea580c"),
            Notification.TargetGroup.INSTITUTION: ("المؤسسات", "#059669"),
            # Notification.TargetGroup.SPECIFIC: ("محددون", "#475569"),
        }
        lbl, col = group_colors.get(obj.target_group, (obj.get_target_group_display(), "#64748b"))
        return badge(lbl, bg=col)

    @admin.display(description="المستلمون")
    def recipients_count(self, obj):
        c = obj.recipients.count()
        return format_html('<strong>{}</strong> مستلم', c)

    @admin.display(description="المقروءة")
    def read_count(self, obj):
        r = obj.recipients.filter(is_read=True).count()
        total = obj.recipients.count()
        if total == 0:
            return "0"
        percent = int((r / total) * 100)
        return format_html('{} / {} <span style="color:#64748b;font-size:11px;">({}%)</span>', r, total, percent)

    def save_model(self, request, obj, form, change):
        if not obj.created_by:
            obj.created_by = request.user
        super().save_model(request, obj, form, change)
        if obj.target_group != Notification.TargetGroup.SPECIFIC:
            obj.distribute()

    def save_related(self, request, form, formsets, change):
        super().save_related(request, form, formsets, change)
        form.instance.distribute()


@admin.register(NotificationRecipient)
class NotificationRecipientAdmin(admin.ModelAdmin):
    """سجل تسليم وقراءة الإشعارات للمستخدمين."""

    list_display = ("notification", "user", "is_read_badge", "is_deleted_badge", "read_at", "created_at")
    list_filter = ("is_read", "is_deleted", "notification__source", "created_at")
    search_fields = ("user__username", "user__full_name", "user__phone", "notification__title")
    raw_id_fields = ("notification", "user")
    date_hierarchy = "created_at"
    list_per_page = 30

    @admin.display(description="حالة القراءة")
    def is_read_badge(self, obj):
        if obj.is_read:
            return badge("تمت القراءة", bg="#059669")
        return badge("جديد غير مقروء", bg="#d97706")

    @admin.display(description="الحذف من المستخدم")
    def is_deleted_badge(self, obj):
        if obj.is_deleted:
            return badge("محذوف", bg="#dc2626")
        return badge("نشط", bg="#10b981")


@admin.register(WebPushDevice)
class WebPushDeviceAdmin(admin.ModelAdmin):
    """أجهزة اشتراكات إشعارات المتصفح الفورية للمستخدمين."""

    list_display = ("user", "endpoint_preview", "is_active", "created_at", "updated_at")
    list_filter = ("is_active", "created_at")
    search_fields = ("user__username", "user__full_name", "user__phone", "endpoint", "user_agent")
    raw_id_fields = ("user",)
    date_hierarchy = "created_at"
    list_per_page = 30

    @admin.display(description="الرابط (Endpoint)")
    def endpoint_preview(self, obj):
        ep = obj.endpoint or ""
        return ep[:50] + ("..." if len(ep) > 50 else "")


@admin.register(City)
class CityAdmin(admin.ModelAdmin):
    list_display = ("name", "is_active")
    list_filter = ("is_active",)
    search_fields = ("name",)
    list_editable = ("is_active",)


