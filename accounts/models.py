from datetime import timedelta

from django.contrib.auth.models import AbstractUser, UserManager
from django.core.cache import cache
from django.core.exceptions import ValidationError
from django.db import models, transaction
from django.db.models import Q
from django.utils import timezone


class PlatformSettings(models.Model):
    """إعدادات المنصة والاشتراكات وفترات التجربة المجانية — يتحكم بها الأدمن بالكامل."""

    site_name = models.CharField(max_length=100, default="مِهنَتي", verbose_name="اسم المنصة")
    free_mode_enabled = models.BooleanField(
        default=False,
        verbose_name="تفعيل الوضع المجاني الشامل ",
        help_text="عند تفعيله، تصبح جميع الطلبات والخدمات ونشر الوظائف مجانية بدون أي قيود لجميع المستخدمين.",
    )
    free_mode_expires_at = models.DateTimeField(
        null=True,
        blank=True,
        verbose_name="تاريخ انتهاء الوضع المجاني",
        help_text="بعد هذا التاريخ يتوقف الوضع المجاني تلقائياً وتعود باقات الاشتراك للعمل. اتركه فارغاً ليبقى الوضع المجاني مفتوحاً حتى تُطفئه يدوياً.",
    )
    support_country_code = models.CharField(
        max_length=10,
        blank=True,
        default="967",
        verbose_name="رمز الدولة لرقم الدعم",
        help_text="رمز الدولة بدون + (مثال: 967 لليمن، 966 للسعودية، 971 للإمارات، 20 لمصر).",
    )
    support_phone = models.CharField(
        max_length=50,
        blank=True,
        default="771511800",
        verbose_name="هاتف الدعم والاشتراكات",
        help_text="يمكن إدخال رقم يمني أو غير يمني (أو رقم دولي يبدأ بـ +).",
    )
    support_whatsapp = models.CharField(
        max_length=50,
        blank=True,
        default="771511800",
        verbose_name="واتساب الاشتراكات وتأكيد السداد",
        help_text="يمكن إدخال رقم يمني أو غير يمني (يُدمج مع رمز الدولة أعلاه ما لم يبدأ بـ + أو 00).",
    )
    support_telegram = models.CharField(
        max_length=120,
        blank=True,
        default="",
        verbose_name="حساب أو رابط تليجرام للدعم والمساعدة",
        help_text="أدخل معرف التليجرام (مثل @username أو username) أو الرابط الكامل (https://t.me/...).",
    )
    max_shop_selections = models.PositiveIntegerField(
        default=3,
        verbose_name="أقصى عدد محلات/جهات يختارها العامل عند التقديم",
        help_text="كم محل أو مؤسسة يمكن للعامل اختيارها في طلب الوظيفة الواحد (0 = بدون تحديد — يختار الكل).",
    )
    default_max_job_applicants = models.PositiveIntegerField(
        default=5,
        verbose_name="الحد الأقصى الافتراضي لطلبات التقديم على الوظيفة",
        help_text="العدد الافتراضي للمتقدمين قبل إغلاق/تعليق التقديم على الوظيفة تلقائياً (0 = غير محدود).",
    )
    referral_reward_target = models.PositiveIntegerField(
        default=5,
        verbose_name="عدد التسجيلات المطلوبة للحصول على باقة اشتراك (نظام النشر)",
        help_text="كم مستخدم يجب أن يسجل برقم الناشر ليكون مؤهلاً للحصول على باقة اشتراك مجانية.",
    )
    referral_banner_enabled = models.BooleanField(
        default=True,
        verbose_name="تفعيل شريط مكافأة النشر في صفحة الباقات",
        help_text="إظهار أو إخفاء شريط الترويج ومكافأة النشر في أعلى صفحة باقات الاشتراك.",
    )
    referral_banner_text = models.TextField(
        blank=True,
        default="قم بدعوة مستخدمين للتسجيل برقم هاتفك لتحصل على باقة اشتراك مجانية كهدية من إدارة المنصة!",
        verbose_name="نص شريط مكافأة النشر والترويج",
        help_text="النص الترويجي الذي يظهر للمستخدمين في أعلى صفحة الباقات.",
    )

    # ---------- الباقة الافتراضية عند إنشاء الحساب (يحددها الأدمن لكل فئة) ----------
    default_plan_professional = models.ForeignKey(
        "SubscriptionPlan",
        on_delete=models.SET_NULL,
        null=True,
        blank=True,
        related_name="+",
        verbose_name="الباقة الافتراضية للمهنيين والحرفيين",
        help_text="تُمنح تلقائياً لكل حساب مهني جديد عند التسجيل (عدد الوظائف المتاحة يحدده الأدمن في الباقة).",
    )
    default_plan_academic = models.ForeignKey(
        "SubscriptionPlan",
        on_delete=models.SET_NULL,
        null=True,
        blank=True,
        related_name="+",
        verbose_name="الباقة الافتراضية للأكاديميين والمتعلمين",
        help_text="تُمنح تلقائياً لكل حساب أكاديمي جديد عند التسجيل (عدد الوظائف المتاحة يحدده الأدمن في الباقة).",
    )
    default_plan_shop = models.ForeignKey(
        "SubscriptionPlan",
        on_delete=models.SET_NULL,
        null=True,
        blank=True,
        related_name="+",
        verbose_name="الباقة الافتراضية لأصحاب المحلات",
        help_text="تُمنح تلقائياً لكل محل جديد عند التسجيل (عدد الوظائف وفتح الكوادر يحدده الأدمن في الباقة).",
    )
    default_plan_institution = models.ForeignKey(
        "SubscriptionPlan",
        on_delete=models.SET_NULL,
        null=True,
        blank=True,
        related_name="+",
        verbose_name="الباقة الافتراضية للمؤسسات التعليمية",
        help_text="تُمنح تلقائياً لكل مؤسسة جديدة عند التسجيل (عدد الوظائف وفتح الكوادر يحدده الأدمن في الباقة).",
    )

    # ---------- صلاحية إعلانات الوظائف وطلبات التوظيف ----------
    default_job_ad_validity_days = models.PositiveIntegerField(
        default=30,
        verbose_name="مدة بقاء إعلان الوظيفة ساريًا (يوم)",
        help_text="بعد انتهاء المدة يتوقف استقبال الطلبات على الإعلان تلقائياً. القيمة 0 تعني إعلان دائم بلا انتهاء.",
    )
    direct_seek_validity_days = models.PositiveIntegerField(
        default=15,
        verbose_name="مدة بقاء طلب التوظيف المباشر ساريًا (يوم)",
        help_text="بعد انتهاء المدة يصبح الطلب غير مرئي لأصحاب العمل. القيمة 0 تعني بلا حد زمني.",
    )
    direct_seek_auto_delete = models.BooleanField(
        default=True,
        verbose_name="حذف طلبات التوظيف المنتهية تلقائياً",
        help_text="عند التفعيل تُحذف الطلبات المنتهية من قاعدة البيانات نهائياً عند أول فحص دوري.",
    )

    subscription_terms_note = models.TextField(
        blank=True,
        default="الطلب الأول مجاني دائماً لكافة المستخدمين. للاستفادة من طلبات إضافية يرجى تفعيل إحدى باقات الاشتراك.",
        verbose_name="ملاحظة شروط الاشتراك والأسعار (تظهر للمستخدمين)",
    )

    # ---------- حدود إلزام المستخدم بإكمال بياناته قبل المتابعة ----------
    complete_profile_after_job_posts = models.PositiveIntegerField(
        default=0,
        verbose_name="إلزام إكمال البيانات بعد عدد من نشر الوظائف",
        help_text="عدد الوظائف التي يمكن لصاحب العمل نشرها قبل إلزامه بإكمال بياناته (0 = بدون إلزام).",
    )
    complete_profile_after_job_requests = models.PositiveIntegerField(
        default=0,
        verbose_name="إلزام إكمال البيانات بعد عدد من طلبات الوظائف",
        help_text="عدد طلبات الوظائف أو التقديمات التي يمكن للعامل إرسالها قبل إلزامه بإكمال بياناته (0 = بدون إلزام).",
    )
    complete_profile_after_job_opens = models.PositiveIntegerField(
        default=0,
        verbose_name="إلزام إكمال البيانات بعد عدد من فتح الوظائف",
        help_text="عدد الوظائف التي يمكن للمستخدم فتح تفاصيلها قبل إلزامه بإكمال بياناته (0 = بدون إلزام).",
    )
    complete_profile_after_profile_opens = models.PositiveIntegerField(
        default=0,
        verbose_name="إلزام إكمال البيانات بعد عدد من فتح ملفات الأشخاص",
        help_text="عدد ملفات الأشخاص التي يمكن للمستخدم فتحها قبل إلزامه بإكمال بياناته (0 = بدون إلزام).",
    )
    unverified_employer_max_requests = models.PositiveIntegerField(
        default=0,
        verbose_name="الحد الأقصى لطلبات الوظائف للمحلات والمؤسسات قبل توثيق الحساب",
        help_text="عدد طلبات الوظائف المباشرة التي يمكن للمحل أو المؤسسة استقبالها قبل توثيق الحساب وإكمال بياناته، وبعدها يتوقف ظهوره للباحثين حتى يتم التوثيق (0 = بدون حد).",
    )

    class Meta:
        verbose_name = "إعدادات المنصة والباقات"
        verbose_name_plural = "إعدادات المنصة والباقات"

    def __str__(self):
        mode = "مجاني شامل" if self.is_free_mode_active else " نظام الباقات"
        return f"إعدادات المنصة والاشتراكات — {mode}"

    @property
    def is_free_mode_active(self):
        """هل الوضع المجاني الشامل مفعّل فعلياً وما زال ضمن مدته المحددة؟

        يكون الوضع المجاني فعالاً إذا كان المفتاح مفعّلاً، ولم ينتهِ تاريخ الانتهاء
        المحدد. ترك تاريخ الانتهاء فارغاً يعني أن الوضع المجاني مفتوح بلا حد زمني
        حتى يقوم الأدمن بإطفائه يدوياً.
        """
        if not self.free_mode_enabled:
            return False
        if self.free_mode_expires_at is None:
            return True
        return self.free_mode_expires_at > timezone.now()

    @property
    def free_mode_remaining_days(self):
        """عدد الأيام المتبقية في الوضع المجاني (None يعني بلا حد زمني)."""
        if not self.is_free_mode_active:
            return 0
        if self.free_mode_expires_at is None:
            return None
        return max(0, (self.free_mode_expires_at - timezone.now()).days + 1)

    @classmethod
    def get_settings(cls):
        cached = cache.get("platform_settings")
        if cached is not None:
            return cached
        obj, _ = cls.objects.get_or_create(id=1)
        cache.set("platform_settings", obj, 300)
        return obj

    def save(self, *args, **kwargs):
        super().save(*args, **kwargs)
        cache.delete("platform_settings")
        return self

    def resolve_default_plan(self, role, worker_type=None):
        """إرجاع الباقة الافتراضية المناسبة لفئة الحساب التي يحددها الأدمن."""
        try:
            if role == "worker":
                if worker_type == "academic":
                    return self.default_plan_academic
                return self.default_plan_professional
            if role == "institution":
                return self.default_plan_institution
            return self.default_plan_shop
        except SubscriptionPlan.DoesNotExist:
            cache.delete("platform_settings")
            return None

    @property
    def clean_whatsapp_number(self):
        num = (self.support_whatsapp or self.support_phone or "").strip()
        if not num:
            cc = "".join(c for c in (self.support_country_code or "967") if c.isdigit()) or "967"
            return f"{cc}771511800"
        if num.startswith("+"):
            digits = "".join(c for c in num[1:] if c.isdigit())
            return digits or "967771511800"
        if num.startswith("00"):
            digits = "".join(c for c in num[2:] if c.isdigit())
            return digits or "967771511800"
        digits = "".join(c for c in num if c.isdigit())
        if not digits:
            return "967771511800"
        cc = "".join(c for c in (self.support_country_code or "967") if c.isdigit()) or "967"
        if digits.startswith(cc) and len(digits) > len(cc) + 5:
            return digits
        return cc + digits.lstrip("0")

    @property
    def whatsapp_url(self):
        return f"https://wa.me/{self.clean_whatsapp_number}"

    @property
    def telegram_url(self):
        raw = (self.support_telegram or "").strip()
        if not raw:
            return ""
        if raw.startswith("http://") or raw.startswith("https://"):
            return raw
        if raw.startswith("t.me/"):
            return f"https://{raw}"
        username = raw.lstrip("@").strip()
        return f"https://t.me/{username}" if username else ""

    @property
    def support_phone_display(self):
        raw = (self.support_phone or self.support_whatsapp or "").strip()
        if not raw:
            return ""
        if raw.startswith("+") or raw.startswith("00"):
            return raw
        cc = "".join(c for c in (self.support_country_code or "967") if c.isdigit()) or "967"
        digits = "".join(c for c in raw if c.isdigit())
        if digits.startswith(cc) and len(digits) > len(cc) + 5:
            return f"+{digits}"
        return f"+{cc}{digits.lstrip('0')}"


class PaymentWallet(models.Model):
    """محافظ الدفع الإلكترونية — يديرها الأدمن وتظهر للمستخدم عند الاشتراك."""

    name = models.CharField(max_length=150, verbose_name="اسم المحفظة")
    icon = models.CharField(
        max_length=50, blank=True, default="💳",
        verbose_name="أيقونة أو إيموجي",
        help_text="مثال: 💰 أو 📱 أو رابط صورة صغيرة",
    )
    account_number = models.CharField(
        max_length=100, verbose_name="رقم الحساب / المحفظة",
        help_text="الرقم الذي سيظهر للمستخدم للتحويل إليه.",
    )
    account_name = models.CharField(
        max_length=200, blank=True, default="",
        verbose_name="اسم صاحب الحساب",
        help_text="اسم صاحب المحفظة كما يظهر في التطبيق .",
    )
    payment_note = models.TextField(
        blank=True, default="",
        verbose_name="ملاحظة كيفية التسديد",
        help_text="تعليمات الدفع التي تظهر للمستخدم بعد اختيار هذه المحفظة. مثال: قم بالتحويل ثم أرسل إيصال الدفع عبر الواتساب.",
    )
    is_active = models.BooleanField(default=True, db_index=True, verbose_name="مفعّلة وظاهرة للمستخدمين")
    order = models.PositiveIntegerField(default=0, verbose_name="ترتيب العرض")
    created_at = models.DateTimeField(auto_now_add=True)

    class Meta:
        ordering = ["order", "name"]
        verbose_name = "محفظة دفع"
        verbose_name_plural = "محافظ الدفع الإلكترونية"

    def __str__(self):
        status = "✅" if self.is_active else "❌"
        return f"{status} {self.icon} {self.name} — {self.account_number}"


class SubscriptionPlan(models.Model):
    """باقات الاشتراكات — يحدد الأدمن السعر وعدد الأيام والحدود والمزايا."""

    class TargetRole(models.TextChoices):
        ALL = "all", "لجميع الفئات"
        WORKER = "worker", "المهنيين والأكاديميين (الأفراد)"
        EMPLOYER = "employer", "المحلات والمؤسسات (أصحاب العمل)"
        PROFESSIONAL = "professional", "المهنيين  فقط"
        ACADEMIC = "academic", "الأكاديميين  فقط"
        SHOP_OWNER = "shop_owner", "أصحاب المحلات فقط"
        INSTITUTION = "institution", "المؤسسات التعليمية فقط"

    name = models.CharField(max_length=150, verbose_name="اسم الباقة")
    badge = models.CharField(max_length=50, blank=True, default="", verbose_name="شارة الباقة (مثلاً: الأكثر طلباً)")
    target_role = models.CharField(
        max_length=20, choices=TargetRole.choices, default=TargetRole.ALL, verbose_name="الفئة المستهدفة"
    )
    duration_days = models.PositiveIntegerField(default=30, verbose_name="مدة الاشتراك (بالأيام)", help_text="مثال: 7، 30، 90، 365")
    price = models.DecimalField(max_digits=10, decimal_places=2, default=0, verbose_name="سعر الباقة (ريال)")
    is_free = models.BooleanField(default=False, verbose_name="باقة مجانية / تجريبية")

    job_requests_limit = models.PositiveIntegerField(
        default=10,
        verbose_name="حد فتح/التقديم على الوظائف المتاحة (0 = غير محدود)",
        help_text="كم وظيفة متاحة يستطيع العامل فتحها والتقديم عليها خلال فترة الباقة (خاص بالكوادر).",
    )
    direct_seek_limit = models.PositiveIntegerField(
        default=10,
        verbose_name="حد إنشاء طلبات التوظيف المباشرة (0 = غير محدود)",
        help_text="كم طلب توظيف مباشر يستطيع العامل إنشاؤه خلال فترة الباقة (خاص بالكوادر).",
    )
    job_posts_limit = models.PositiveIntegerField(
        default=5,
        verbose_name="حد نشر إعلانات الوظائف (0 = غير محدود)",
        help_text="كم وظيفة يمكن لصاحب العمل نشرها خلال فترة الباقة (خاص بالمنشآت).",
    )
    applicant_unlocks_limit = models.PositiveIntegerField(
        default=20,
        verbose_name="حد فتح الملفات   والأشخاص (0 = غير محدود)",
        help_text="كم ملف شخص في دليل المهنيين/الأكاديميين يمكن لصاحب العمل فتحه والتواصل معه خلال الباقة.",
    )
    job_ad_validity_days = models.PositiveIntegerField(
        null=True, blank=True,
        verbose_name="مدة بقاء إعلان الوظيفة ساريًا (يوم)",
        help_text="اتركه فارغاً لاستخدام المدة العامة. 0 = إعلان دائم بلا انتهاء.",
    )
    max_job_applicants = models.PositiveIntegerField(
        null=True, blank=True,
        verbose_name="حد المتقدمين لكل إعلان وظيفة",
        help_text="اتركه فارغاً لاستخدام الحد العام. 0 = غير محدود.",
    )
    direct_seek_validity_days = models.PositiveIntegerField(
        null=True, blank=True,
        verbose_name="مدة بقاء طلب التوظيف المباشر ساريًا (يوم)",
        help_text="اتركه فارغاً لاستخدام المدة العامة. 0 = بلا حد زمني.",
    )

    features = models.TextField(
        blank=True,
        verbose_name="مزايا الباقة (سطر لكل ميزة)",
        help_text="اكتب كل ميزة في سطر منفصل، وستظهر كنقاط مرتبة في صفحة الاشتراك.",
    )
    is_active = models.BooleanField(default=True, db_index=True, verbose_name="مفعّلة وظاهرة للمستخدمين")
    order = models.PositiveIntegerField(default=0, verbose_name="ترتيب العرض")
    created_at = models.DateTimeField(auto_now_add=True)

    class Meta:
        ordering = ["order", "price", "duration_days"]
        verbose_name = "باقة اشتراك"
        verbose_name_plural = "باقات الاشتراكات والأسعار"

    def __str__(self):
        price_str = "مجانية" if self.is_free or self.price == 0 else f"{self.price:g} ريال"
        return f"{self.name} [{self.get_target_role_display()}] ({self.duration_days} يوم — {price_str})"

    def feature_list(self):
        if not self.features:
            return []
        return [f.strip() for f in self.features.splitlines() if f.strip()]

    def matches_user(self, user, worker_type=None):
        """هل هذه الباقة تصلح لهذا المستخدم حسب دوره وفئته الدقيقة؟"""
        if self.target_role == self.TargetRole.ALL:
            return True
        if user.is_worker():
            if self.target_role == self.TargetRole.WORKER:
                return True
            if worker_type is None:
                profile = getattr(user, "worker_profile", None)
                worker_type = getattr(profile, "worker_type", None)
            if self.target_role == self.TargetRole.PROFESSIONAL:
                return worker_type == "professional"
            if self.target_role == self.TargetRole.ACADEMIC:
                return worker_type == "academic"
            return False
        if user.is_shop_owner():
            return self.target_role in (self.TargetRole.EMPLOYER, self.TargetRole.SHOP_OWNER)
        if user.is_institution():
            return self.target_role in (self.TargetRole.EMPLOYER, self.TargetRole.INSTITUTION)
        return False

    def resolve_job_ad_validity_days(self):
        settings = PlatformSettings.get_settings()
        if self.job_ad_validity_days is None:
            return settings.default_job_ad_validity_days
        return self.job_ad_validity_days

    def resolve_max_job_applicants(self):
        settings = PlatformSettings.get_settings()
        if self.max_job_applicants is None:
            return settings.default_max_job_applicants
        return self.max_job_applicants

    def resolve_direct_seek_validity_days(self):
        settings = PlatformSettings.get_settings()
        if self.direct_seek_validity_days is None:
            return settings.direct_seek_validity_days
        return self.direct_seek_validity_days


class UserSubscription(models.Model):
    """سجل اشتراكات المستخدمين الفعلية."""

    class Status(models.TextChoices):
        ACTIVE = "active", "نشط وفعال"
        EXPIRED = "expired", "⌛ منتهي الصلاحية"
        CANCELLED = "cancelled", "ملغي"

    user = models.ForeignKey(
        "accounts.User", on_delete=models.CASCADE, related_name="subscriptions", verbose_name="المستخدم"
    )
    plan = models.ForeignKey(
        SubscriptionPlan, on_delete=models.SET_NULL, null=True, related_name="user_subscriptions", verbose_name="الباقة"
    )
    start_date = models.DateTimeField(default=timezone.now, verbose_name="تاريخ بدء الاشتراك")
    end_date = models.DateTimeField(verbose_name="تاريخ انتهاء الاشتراك")
    status = models.CharField(max_length=20, choices=Status.choices, default=Status.ACTIVE, verbose_name="حالة الاشتراك")

    job_requests_used = models.PositiveIntegerField(default=0, verbose_name="الوظائف المفتوحة/المتقدمة عليها المستهلكة")
    direct_seek_used = models.PositiveIntegerField(default=0, verbose_name="طلبات التوظيف المباشرة المستهلكة")
    job_posts_used = models.PositiveIntegerField(default=0, verbose_name="الوظائف المنشورة المستهلكة")
    applicant_unlocks_used = models.PositiveIntegerField(default=0, verbose_name="أرقام المتقدمين المفتوحة")

    is_paid = models.BooleanField(default=True, verbose_name="مدفوع / معتمد")
    notes = models.TextField(blank=True, verbose_name="ملاحظات الإدارة / رقم الحوالة")
    created_at = models.DateTimeField(auto_now_add=True)

    class Meta:
        ordering = ["-start_date"]
        verbose_name = "اشتراك مستخدم"
        verbose_name_plural = "اشتراكات المستخدمين"

    def __str__(self):
        return f"{self.user.display_name} — {self.plan.name if self.plan else 'اشتراك مخصص'}"

    def is_valid(self):
        return self.status == self.Status.ACTIVE and self.end_date >= timezone.now()

    def remaining_days(self):
        if self.end_date < timezone.now():
            return 0
        return max(0, (self.end_date - timezone.now()).days + 1)

    def clean(self):
        super().clean()
        if hasattr(self, "user") and hasattr(self, "plan") and self.user and self.plan:
            if not self.plan.matches_user(self.user):
                raise ValidationError(
                    {"plan": "هذه الباقة غير مخصصة لفئة هذا المستخدم — يرجى اختيار باقة تناسب دوره (مهني/أكاديمي/محل/مؤسسة)."}
                )

    def save(self, *args, **kwargs):
        super().save(*args, **kwargs)
        # مزامنة اشتراك المستخدم فورياً
        u = self.user
        if self.is_valid():
            u.is_subscribed = True
            u.subscription_expires_at = self.end_date
            u.save(update_fields=["is_subscribed", "subscription_expires_at"])
        elif not u.subscriptions.filter(status=self.Status.ACTIVE, end_date__gte=timezone.now()).exists():
            u.is_subscribed = False
            u.free_jobs_quota = 0
            u.free_seek_quota = 0
            u.free_posts_quota = 0
            u.free_unlocks_quota = 0
            u.save(update_fields=[
                "is_subscribed",
                "free_jobs_quota",
                "free_seek_quota",
                "free_posts_quota",
                "free_unlocks_quota",
            ])


class PlatformDiscoverySource(models.Model):
    """جدول وسائل التعرف على المنصة (قنوات الانتشار) — يديرها الأدمن وتظهر في صفحة إنشاء الحساب."""
    name = models.CharField(max_length=120, unique=True, verbose_name="اسم الوسيلة / القناة")
    icon = models.CharField(max_length=50, blank=True, default="🌐", verbose_name="الأيقونة أو الرمز")
    order = models.PositiveIntegerField(default=0, verbose_name="ترتيب الظهور")
    is_active = models.BooleanField(default=True, verbose_name="مفعّلة")
    created_at = models.DateTimeField(auto_now_add=True, verbose_name="تاريخ الإضافة")

    class Meta:
        verbose_name = "وسيلة التعرف على المنصة"
        verbose_name_plural = "وسائل التعرف على المنصة (الانتشار)"
        ordering = ["order", "id"]

    def __str__(self):
        return f"{self.icon} {self.name}".strip()


class City(models.Model):
    """المدن المعتمدة في المنصة — تُحفظ بدون تشكيلات وتُستخدم في الفلترة الثابتة."""

    name = models.CharField(max_length=100, unique=True, verbose_name="اسم المدينة")
    is_active = models.BooleanField(default=True, verbose_name="نشطة")

    class Meta:
        ordering = ["name"]
        verbose_name = "مدينة"
        verbose_name_plural = "المدن"

    def save(self, *args, **kwargs):
        from .utils import strip_arabic_diacritics

        self.name = strip_arabic_diacritics(self.name)
        super().save(*args, **kwargs)

    def __str__(self):
        return self.name


class User(AbstractUser):
    """مستخدم مخصص: عامل / صاحب محل / مؤسسة تعليمية"""

    class Roles(models.TextChoices):
        WORKER = "worker", "صاحب مهنة"
        SHOP_OWNER = "shop_owner", "صاحب محل"
        INSTITUTION = "institution", "مؤسسة تعليمية"

    class VerificationStatus(models.TextChoices):
        PENDING = "pending", "⏳ قيد المراجعة والتوثيق"
        VERIFIED = "verified", "موثّق ومعتمد"
        REJECTED = "rejected", "يحتاج تصحيح بيانات"

    class IssueField(models.TextChoices):
        ID_IMAGE = "id_image", "صورة البطاقة"
        LOCATION = "location", "الموقع والعنوان الجغرافي"
        INFO = "info", "البيانات الشخصية / الاسم"
        LICENSE = "license", "السجل التجاري  "
        OTHER = "other", "ملاحظة أخرى"

    class AuthProgressStep(models.TextChoices):
        NONE = "", "لم يبدأ"
        VERIFY_OTP = "verify_otp", "التحقق من الرمز"
        SET_PASSWORD = "set_password", "تعيين كلمة المرور"
        ACADEMIC_ONBOARDING = "academic_onboarding", "اختيار المهن"
        ACADEMIC_ONBOARDING_SKILLS = "academic_onboarding_skills", "اختيار المهارات"
        COMPLETED = "completed", "مكتمل"

    class Gender(models.TextChoices):
        MALE = "male", "ذكر"
        FEMALE = "female", "أنثى"

    class MaritalStatus(models.TextChoices):
        SINGLE = "single", "أعزب / عزباء"
        MARRIED = "married", "متزوج / متزوجة"
        DIVORCED = "divorced", "مطلق / مطلقة"
        WIDOWED = "widowed", "أرمل / أرملة"

    class OtpDeliveryMethod(models.TextChoices):
        PHONE = "phone", "رسالة نصية (SMS)"
        EMAIL = "email", "البريد الإلكتروني"

    role = models.CharField(max_length=20, choices=Roles.choices, verbose_name="نوع الحساب")
    full_name = models.CharField(max_length=150, blank=True, verbose_name="الاسم الكامل")
    phone = models.CharField(max_length=20, blank=True, verbose_name="رقم الهاتف")
    whatsapp = models.CharField(max_length=20, blank=True, verbose_name="رقم الواتساب ")
    city = models.CharField(max_length=100, blank=True, verbose_name="المدينة")
    gender = models.CharField(
        max_length=10, choices=Gender.choices, default="", blank=True, verbose_name="الجنس"
    )
    age = models.PositiveIntegerField(null=True, blank=True, verbose_name="العمر")
    notes = models.TextField(blank=True, default="", verbose_name="ملاحظات إضافية")
    profile_completed = models.BooleanField(
        default=False,
        db_index=True,
        verbose_name="اكتملت بيانات الملف الشخصي",
    )

    # حالة التوثيق والتحقق من فريق الدعم
    verification_status = models.CharField(
        max_length=20,
        choices=VerificationStatus.choices,
        default=VerificationStatus.PENDING,
        db_index=True,
        verbose_name="حالة توثيق الحساب",
    )
    verification_rejection_reason = models.TextField(
        blank=True,
        verbose_name="رسالة الدعم للمستخدم (سبب طلب التعديل)",
        help_text="تظهر هذه الرسالة مباشرة للمستخدم في لوحة تحكمه لإرشاده لما يجب تعديله.",
    )
    verification_issue_field = models.CharField(
        max_length=30,
        choices=IssueField.choices,
        blank=True,
        default="",
        verbose_name="موضع الخلل المحدد",
        help_text="يحدد الزر التفاعلي المباشر الذي سيظهر للمستخدم لإصلاح المشكلة فوراً.",
    )
    verified_at = models.DateTimeField(null=True, blank=True, verbose_name="تاريخ الاعتماد والتوثيق")

    # نظام الرصيد وفترات التجربة المجانية والاشتراكات
    free_jobs_quota = models.PositiveIntegerField(
        default=1,
        verbose_name="رصيد الوظائف المجانية المتبقية لفتح/التقديم",
        help_text="عدد الوظائف المتاحة التي يمكن فتحها والتقديم عليها مجاناً خلال الفترة التجريبية.",
    )
    free_seek_quota = models.PositiveIntegerField(
        default=1,
        verbose_name="رصيد طلبات التوظيف المباشرة المجانية المتبقية",
        help_text="عدد طلبات التوظيف المباشرة المجانية المتاحة خلال الفترة التجريبية.",
    )
    free_posts_quota = models.PositiveIntegerField(
        default=3,
        verbose_name="رصيد إعلانات الوظائف المجانية لأصحاب العمل",
    )
    job_posts_lifetime = models.PositiveIntegerField(
        default=0,
        verbose_name="إجمالي الوظائف المنشورة (تراكمي)",
    )
    free_unlocks_quota = models.PositiveIntegerField(
        default=0,
        verbose_name="رصيد فتح الملفات  المجاني لأصحاب العمل",
        help_text="كم ملف شخص في دليل الكوادر يمكن فتحه خلال الفترة التجريبية قبل الحاجة لاشتراك.",
    )
    free_trial_expires_at = models.DateTimeField(
        null=True,
        blank=True,
        verbose_name="تاريخ انتهاء الفترة التجريبية المجانية",
    )
    is_subscribed = models.BooleanField(
        default=False,
        verbose_name="مشترك في باقة مدفوعة",
    )
    subscription_expires_at = models.DateTimeField(
        null=True,
        blank=True,
        verbose_name="تاريخ انتهاء الاشتراك",
    )
    free_plan_granted = models.BooleanField(
        default=False,
        verbose_name="تم منحه الباقة المجانية",
        help_text="يُفعّل لمرة واحدة عند منح المستخدم الباقة المجانية الافتراضية.",
    )
    registered_in_free_mode = models.BooleanField(
        default=False,
        verbose_name="تم فتح حسابه في الوضع المجاني",
        help_text="يُحدد ما إذا كان الحساب قد أُنشئ أثناء تفعيل الوضع المجاني الشامل.",
    )
    discovery_source = models.ForeignKey(
        PlatformDiscoverySource,
        on_delete=models.SET_NULL,
        null=True,
        blank=True,
        related_name="users",
        verbose_name="كيف تعرفت على المنصة؟",
    )

    # تتبع تقدم المستخدم وحفظ رمز التحقق في قاعدة البيانات للاستمرارية بعد الخروج من المتصفح
    auth_progress_step = models.CharField(
        max_length=40,
        choices=AuthProgressStep.choices,
        default=AuthProgressStep.NONE,
        blank=True,
        db_index=True,
        verbose_name="مرحلة التقدم الحالية",
    )
    last_visited_url = models.CharField(
        max_length=255,
        blank=True,
        default="",
        verbose_name="آخر شاشة زارها المستخدم",
    )
    onboarding_completed = models.BooleanField(
        default=False,
        verbose_name="اكتمل الإعداد الأولي",
    )
    password_reset_pending = models.BooleanField(
        default=False,
        verbose_name="بانتظار إعادة تعيين كلمة المرور",
    )
    is_blocked = models.BooleanField(
        default=False,
        db_index=True,
        verbose_name="محظور",
    )
    pending_otp_code = models.CharField(
        max_length=12,
        blank=True,
        default="",
        verbose_name="رمز التحقق المعلق",
    )
    class OtpPurpose(models.TextChoices):
        REGISTER = "register", "تأكيد التسجيل"
        LOGIN = "login", "تسجيل الدخول"
        RESET_PASSWORD = "reset_password", "استعادة كلمة السر"
        SET_PASSWORD = "set_password", "تعيين كلمة السر"
        DELETE_ACCOUNT = "delete_account", "حذف الحساب"

    pending_otp_purpose = models.CharField(
        max_length=30,
        choices=OtpPurpose.choices,
        blank=True,
        default="",
        verbose_name="غرض رمز التحقق",
    )
    pending_otp_issued_at = models.DateTimeField(
        null=True,
        blank=True,
        verbose_name="وقت إرسال رمز التحقق",
    )
    pending_otp_expires_at = models.DateTimeField(
        null=True,
        blank=True,
        verbose_name="وقت انتهاء رمز التحقق",
    )
    otp_delivery_method = models.CharField(
        max_length=20,
        choices=OtpDeliveryMethod.choices,
        default="",
        blank=True,
        verbose_name="طريقة التحقق المختارة",
    )

    def has_active_pending_otp(self):
        """هل يوجد رمز تحقق فعال وغير منتهي الصلاحية في قاعدة البيانات؟"""
        return bool(
            self.pending_otp_code
            and self.pending_otp_expires_at
            and self.pending_otp_expires_at > timezone.now()
        )

    def clear_pending_otp(self, save=True):
        """تنظيف بيانات رمز التحقق المعلق من قاعدة البيانات."""
        self.pending_otp_code = ""
        self.pending_otp_purpose = ""
        self.pending_otp_issued_at = None
        self.pending_otp_expires_at = None
        if save:
            self.save(
                update_fields=[
                    "pending_otp_code",
                    "pending_otp_purpose",
                    "pending_otp_issued_at",
                    "pending_otp_expires_at",
                ]
            )

    def get_resume_url(self):
        """إرجاع رابط آخر شاشة محفوظة للمستخدم لاستئناف تقدمه بعد إغلاق المتصفح."""
        from django.urls import reverse
        from .auth_flow import is_safe_resume_path

        if not self.onboarding_completed and self.is_worker():
            if self.auth_progress_step == self.AuthProgressStep.ACADEMIC_ONBOARDING:
                return reverse("accounts:academic_onboarding")
            if self.auth_progress_step == self.AuthProgressStep.ACADEMIC_ONBOARDING_SKILLS:
                return reverse("accounts:academic_onboarding_skills")

        if self.last_visited_url and is_safe_resume_path(self.last_visited_url):
            return self.last_visited_url

        if self.is_staff or self.is_superuser:
            return reverse("admin_dashboard")
        return reverse("accounts:dashboard")

    def is_worker(self):
        return self.role == self.Roles.WORKER

    def is_shop_owner(self):
        return self.role == self.Roles.SHOP_OWNER

    def is_institution(self):
        return self.role == self.Roles.INSTITUTION

    def is_employer(self):
        """صاحب عمل: محل أو مؤسسة تعليمية (كلاهما ينشر وظائف ويبحث عن عمال)."""
        return self.role in (self.Roles.SHOP_OWNER, self.Roles.INSTITUTION)

    def clean(self):
        super().clean()
        # فصل وتصفير الأرصدة غير الخاصة بفئة المستخدم تماماً
        if self.role == self.Roles.WORKER:
            self.free_posts_quota = 0
        elif self.role in (self.Roles.SHOP_OWNER, self.Roles.INSTITUTION):
            self.free_jobs_quota = 0
            self.free_seek_quota = 0

    def save(self, *args, **kwargs):
        # تنظيف اسم المدينة من التشكيلات وحفظها في جدول المدن
        update_fields = kwargs.get("update_fields")
        if self.city and (update_fields is None or "city" in update_fields):
            from .utils import clean_and_register_city

            self.city = clean_and_register_city(self.city)

        # فصل وتصفير الأرصدة غير الخاصة بالفئة قبل الحفظ
        if self.role == self.Roles.WORKER:
            if self.free_posts_quota != 0:
                self.free_posts_quota = 0
                if update_fields is not None and "free_posts_quota" not in update_fields:
                    kwargs["update_fields"] = list(update_fields) + ["free_posts_quota"]
        elif self.role in (self.Roles.SHOP_OWNER, self.Roles.INSTITUTION):
            if self.free_jobs_quota != 0:
                self.free_jobs_quota = 0
                if update_fields is not None and "free_jobs_quota" not in update_fields:
                    kwargs["update_fields"] = list(update_fields) + ["free_jobs_quota"]
            if self.free_seek_quota != 0:
                self.free_seek_quota = 0
                if update_fields is not None and "free_seek_quota" not in update_fields:
                    kwargs["update_fields"] = list(update_fields) + ["free_seek_quota"]
        super().save(*args, **kwargs)

    def is_verified(self):
        """هل الحساب موثّق ومعتمد من فريق الدعم؟"""
        return self.verification_status == self.VerificationStatus.VERIFIED or self.is_superuser

    def is_pending_verification(self):
        """هل الحساب بانتظار المراجعة والتوثيق؟"""
        return self.verification_status == self.VerificationStatus.PENDING

    def is_rejected_verification(self):
        """هل تم إرجاع الحساب لوجود خلل في البيانات يحتاج تصحيح؟"""
        return self.verification_status == self.VerificationStatus.REJECTED

    def mark_verified(self):
        """اعتماد وتوثيق الحساب وتفعيل عداد الباقة المجانية الهدية من لحظة التوثيق."""
        self.verification_status = self.VerificationStatus.VERIFIED
        self.verification_rejection_reason = ""
        self.verification_issue_field = ""
        self.verified_at = timezone.now()
        self.save(
            update_fields=[
                "verification_status",
                "verification_rejection_reason",
                "verification_issue_field",
                "verified_at",
            ]
        )
        self.clear_verification_images()

    def clear_verification_images(self):
        """حذف كافة الصور والوثائق المرسلة من قاعدة البيانات والتخزين عند اعتماد وتوثيق الحساب."""
        try:
            wp = getattr(self, "worker_profile", None)
            if wp and wp.id_image:
                try:
                    wp.id_image.delete(save=False)
                except Exception:
                    pass
                wp.id_image = ""
                wp.save(update_fields=["id_image"])

            sp = getattr(self, "shop_profile", None)
            if sp and sp.id_image:
                try:
                    sp.id_image.delete(save=False)
                except Exception:
                    pass
                sp.id_image = ""
                sp.save(update_fields=["id_image"])

            ip = getattr(self, "institution_profile", None)
            if ip and ip.id_image:
                try:
                    ip.id_image.delete(save=False)
                except Exception:
                    pass
                ip.id_image = ""
                ip.save(update_fields=["id_image"])
        except Exception as e:
            import logging
            logging.getLogger(__name__).error(f"[User Verification] خطأ أثناء حذف صور المستخدم {self.pk}: {e}")

    def get_active_subscription(self):
        """الحصول على الاشتراك الفعال الساري للمستخدم (الأحدث نهايةً إن وُجد أكثر من واحد)."""
        now = timezone.now()
        sub = (
            self.subscriptions.filter(
                status=UserSubscription.Status.ACTIVE,
                end_date__gte=now,
            )
            .order_by("-end_date")
            .first()
        )
        if sub is not None:
            return sub
        return None

    def refresh_subscription_status(self):
        """مزامنة حالة الاشتراك مع سجلات الاشتراكات الفعلية عند كل فتح أو حدث.

        - تحويل الاشتراكات النشطة المنتهية زمنياً إلى منتهية الصلاحية في قاعدة البيانات.
        - إن وُجد اشتراك نشط ساري: تفعيل is_subscribed وتحديث تاريخ الانتهاء.
        - إن لم يوجد أي اشتراك ساري: إلغاء التفعيل وتصفير الأرصدة المجانية عند انتهاء الباقة أو الفترة التجريبية.
        لا تتم أي كتابة إلا عند وجود اختلاف فعلي لتجنب إثقال قاعدة البيانات.
        """
        now = timezone.now()
        self.subscriptions.filter(
            status=UserSubscription.Status.ACTIVE,
            end_date__lt=now,
        ).update(status=UserSubscription.Status.EXPIRED)

        sub = (
            self.subscriptions.filter(
                status=UserSubscription.Status.ACTIVE,
                end_date__gte=now,
            )
            .order_by("-end_date")
            .first()
        )
        if sub is not None:
            fields = []
            if not self.is_subscribed:
                self.is_subscribed = True
                fields.append("is_subscribed")
            if self.subscription_expires_at != sub.end_date:
                self.subscription_expires_at = sub.end_date
                fields.append("subscription_expires_at")
            if fields:
                self.save(update_fields=fields)
            return True

        fields_to_clear = []
        has_sub_history = self.subscriptions.exists()
        if self.is_subscribed and (
            has_sub_history
            or (self.subscription_expires_at is not None and self.subscription_expires_at < now)
        ):
            self.is_subscribed = False
            fields_to_clear.append("is_subscribed")

        if has_sub_history or not self.is_trial_period_active():
            for q_field in ("free_jobs_quota", "free_seek_quota", "free_posts_quota", "free_unlocks_quota"):
                if getattr(self, q_field, 0) != 0:
                    setattr(self, q_field, 0)
                    fields_to_clear.append(q_field)

        if fields_to_clear:
            self.save(update_fields=fields_to_clear)
        return False

    def is_trial_period_active(self):
        """التحقق مما إذا كان الحساب يمتلك فترة تجريبية سابقة لم تنتهِ بعد."""
        if not self.is_verified():
            return False
        if self.subscriptions.exists():
            return False
        now = timezone.now()
        if self.free_trial_expires_at is not None:
            return self.free_trial_expires_at >= now
        return False

    def apply_default_plan(self, worker_type=None):
        """منح الباقة الافتراضية/المجانية لكل فئة عند إنشاء الحساب لمرة واحدة فقط.

        تُنشئ اشتراكاً فعلياً (UserSubscription) فتُصبح حدود الباقة — التي يضبطها
        الأدمن — هي المرجع لعدد الوظائف المنشورة، وعدد الكوادر المفتوحة، وعدد
        الطلبات المتاحة. لا تُمنح إذا كان الحساب قد فُتح في الوضع المجاني أو
        سبق منحه الباقة المجانية أو لديه سجل اشتراكات.
        """
        if self.is_superuser or self.is_staff:
            return None
        if self.free_plan_granted or self.registered_in_free_mode or self.subscriptions.exists():
            return None
        settings = PlatformSettings.get_settings()
        if settings.is_free_mode_active:
            return None
        if worker_type is None:
            profile = getattr(self, "worker_profile", None)
            worker_type = getattr(profile, "worker_type", None)
        plan = settings.resolve_default_plan(self.role, worker_type)
        if plan is None or not plan.is_active or not plan.matches_user(self, worker_type):
            plan = None
            free_candidates = (
                SubscriptionPlan.objects.filter(is_active=True)
                .filter(models.Q(is_free=True) | models.Q(price=0))
                .order_by("order", "id")
            )
            for cand in free_candidates:
                if cand.matches_user(self, worker_type):
                    plan = cand
                    break
        if plan is None:
            return None
        now = timezone.now()
        end_date = now + timedelta(days=max(1, plan.duration_days))
        UserSubscription.objects.create(
            user=self,
            plan=plan,
            start_date=now,
            end_date=end_date,
            status=UserSubscription.Status.ACTIVE,
            is_paid=plan.is_free or plan.price == 0,
            notes="باقة مجانية تُمنح تلقائياً لمرة واحدة عند إنشاء الحساب",
        )
        # الاعتماد كلياً على حدود الباقة الممنوحة وعدم ترك رصيد تجربة احتياطي بعد انتهائها
        self.free_plan_granted = True
        self.is_subscribed = True
        self.subscription_expires_at = end_date
        self.free_jobs_quota = 0
        self.free_seek_quota = 0
        self.free_posts_quota = 0
        self.free_unlocks_quota = 0
        self.free_trial_expires_at = None
        self.save(update_fields=[
            "free_plan_granted", "is_subscribed", "subscription_expires_at",
            "free_jobs_quota", "free_seek_quota", "free_posts_quota", "free_unlocks_quota",
            "free_trial_expires_at",
        ])
        return plan

    def get_live_counters(self, info=None):
        """عدادات حية حسب فئة الحساب تُستخدم للتحديث اللحظي بدون إعادة تحميل.

        تعيد قائمة موحدة لكل الفئات: المهني/الأكاديمي (الطلبات المتاحة)،
        والمحل/المؤسسة (إعلانات الوظائف + الملفات  المفتوحة).
        عند انتهاء أي باقة أو فترة تجريبية يتم تصفير جميع العدادات فوراً.
        """
        if info is None:
            info = self.get_subscription_details()

        def _counter(key, label, remaining, limit=0, used=0, unlimited=False):
            return {
                "key": key,
                "label": label,
                "remaining": remaining,
                "limit": limit,
                "used": used,
                "unlimited": unlimited,
            }

        is_free_mode = bool(info.get("is_free_mode"))
        is_active = bool(info.get("is_active"))
        sub = info.get("sub")
        # اشتراك نشط بلا باقة محددة (مخصص) أو باقة قديمة = بلا حدود
        plan_unlimited = bool(sub and not sub.plan) or bool(info.get("has_package") and sub is None)
        counters = []

        if not is_active and not is_free_mode:
            if self.is_worker():
                counters.append(_counter("job_requests", "التقديم على الوظائف", 0, 0, 0))
                counters.append(_counter("direct_seek", "طلبات التوظيف ", 0, 0, 0))
            else:
                counters.append(_counter("job_posts", "إعلانات الوظائف", 0, 0, 0))
                counters.append(_counter("unlocks", "فتح ملفات", 0, 0, 0))
            return counters

        if self.is_worker():
            remaining = info.get("plan_job_requests_remaining")
            if is_free_mode or plan_unlimited or remaining == "unlimited":
                counters.append(_counter("job_requests", "التقديم على الوظائف", None, unlimited=True))
            elif remaining is not None:
                limit = sub.plan.job_requests_limit if sub and sub.plan else 0
                used = sub.job_requests_used if sub else 0
                counters.append(_counter("job_requests", "التقديم على الوظائف", remaining, limit, used))
            else:
                free = info.get("free_jobs_quota", 0) or 0
                counters.append(_counter("job_requests", "التقديم على الوظائف", free, free, 0))

            seek_remaining = info.get("plan_direct_seek_remaining")
            if is_free_mode or plan_unlimited or seek_remaining == "unlimited":
                counters.append(_counter("direct_seek", "طلبات التوظيف ", None, unlimited=True))
            elif seek_remaining is not None:
                seek_limit = sub.plan.direct_seek_limit if sub and sub.plan else 0
                seek_used = sub.direct_seek_used if sub else 0
                counters.append(_counter("direct_seek", "طلبات التوظيف ", seek_remaining, seek_limit, seek_used))
            else:
                free = info.get("free_seek_quota", 0) or 0
                counters.append(_counter("direct_seek", "طلبات التوظيف ", free, free, 0))
            return counters

        remaining = info.get("plan_job_posts_remaining")
        if is_free_mode or plan_unlimited or remaining == "unlimited":
            counters.append(_counter("job_posts", "إعلانات الوظائف", None, unlimited=True))
        elif remaining is not None:
            limit = sub.plan.job_posts_limit if sub and sub.plan else 0
            used = sub.job_posts_used if sub else 0
            counters.append(_counter("job_posts", "إعلانات الوظائف", remaining, limit, used))
        else:
            free = info.get("free_posts_quota", 0) or 0
            counters.append(_counter("job_posts", "إعلانات الوظائف", free, free, 0))

        unlock = info.get("unlock_stats") or {}
        counters.append(_counter(
            "unlocks",
            "فتح ملفات",
            unlock.get("remaining", 0) if not (is_free_mode or unlock.get("unlimited")) else unlock.get("remaining"),
            unlock.get("limit", 0) or 0,
            unlock.get("used", 0) or 0,
            bool(is_free_mode or unlock.get("unlimited")),
        ))
        return counters

    def is_blocked_by_verification_limit(self, action=None, target_obj=None):
        """هل المستخدم محجوب عن رؤية التفاصيل بسبب رفض الحساب أو استهلاك الحد المفتوح قبل إكمال البيانات؟

        - الإدارة والمشرفون غير محجوبين.
        - المرفوض توثيقه محجوب دائماً.
        - قبل إكمال البيانات (not profile_completed): يُحجب بمجرد استهلاك الحد المحدد من الإدارة.
        - بعد إكمال البيانات وبانتظار التوثيق (profile_completed and not is_verified): يُسمح له بالرؤية ويُحجب الفعل فقط.
        """
        if self.is_superuser or self.is_staff:
            return False
        if self.is_rejected_verification():
            return True
        if not self.profile_completed:
            if action is not None:
                return self.requires_complete_profile_for_action(action, target_obj)
            return self.has_reached_complete_profile_limit()
        return False

    def is_action_blocked_by_verification(self):
        """هل المستخدم محجوب عن تنفيذ الأفعال (تقديم، نشر، تواصل، فتح ملف) بانتظار التوثيق أو لرفضه؟"""
        if self.is_superuser or self.is_staff:
            return False
        if self.is_rejected_verification():
            return True
        return bool(self.profile_completed and not self.is_verified())

    def has_job_application_quota(self):
        """هل يحق للعامل فتح/التقديم على وظيفة متاحة؟"""
        if self.is_superuser or self.is_staff:
            return True
        if not self.is_worker():
            return False
        if self.is_blocked_by_verification_limit("job_open") or self.is_blocked_by_verification_limit("job_request"):
            return False
        settings = PlatformSettings.get_settings()
        if settings.is_free_mode_active:
            return True
        sub = self.get_active_subscription()
        if sub:
            if not sub.plan or sub.plan.job_requests_limit == 0:
                return True
            return sub.job_requests_used < sub.plan.job_requests_limit
        if (
            not self.subscriptions.exists()
            and self.is_subscribed
            and (not self.subscription_expires_at or self.subscription_expires_at >= timezone.now())
        ):
            return True
        if self.is_trial_period_active() and self.free_jobs_quota > 0:
            return True
        return self._has_pre_profile_allowance("job_request") or self._has_pre_profile_allowance("job_open")

    def use_job_application_quota(self):
        """خصم وظيفة واحدة من رصيد الفتح/التقديم أو تسجيلها في الاشتراك."""
        if self.is_superuser or self.is_staff:
            return True
        if not self.is_worker():
            return False
        settings = PlatformSettings.get_settings()
        if settings.is_free_mode_active:
            return True
        sub = self.get_active_subscription()
        if sub:
            sub.job_requests_used += 1
            sub.save(update_fields=["job_requests_used"])
            return True
        if (
            not self.subscriptions.exists()
            and self.is_subscribed
            and (not self.subscription_expires_at or self.subscription_expires_at >= timezone.now())
        ):
            return True
        if self.is_trial_period_active() and self.free_jobs_quota > 0:
            self.free_jobs_quota -= 1
            self.save(update_fields=["free_jobs_quota"])
            return True
        return False

    def has_seek_request_quota(self):
        """هل يحق للعامل إنشاء طلب توظيف مباشر جديد؟"""
        if self.is_superuser or self.is_staff:
            return True
        if not self.is_worker():
            return False
        if self.is_action_blocked_by_verification() or self.is_blocked_by_verification_limit("job_request"):
            return False
        settings = PlatformSettings.get_settings()
        if settings.is_free_mode_active:
            return True
        sub = self.get_active_subscription()
        if sub:
            if not sub.plan or sub.plan.direct_seek_limit == 0:
                return True
            return sub.direct_seek_used < sub.plan.direct_seek_limit
        if (
            not self.subscriptions.exists()
            and self.is_subscribed
            and (not self.subscription_expires_at or self.subscription_expires_at >= timezone.now())
        ):
            return True
        if self.is_trial_period_active() and self.free_seek_quota > 0:
            return True
        return self._has_pre_profile_allowance("job_request")

    def use_seek_request_quota(self):
        """خصم طلب توظيف مباشر واحد من الرصيد أو تسجيله في الاشتراك."""
        if self.is_superuser or self.is_staff:
            return True
        if not self.is_worker():
            return False
        settings = PlatformSettings.get_settings()
        if settings.is_free_mode_active:
            return True
        sub = self.get_active_subscription()
        if sub:
            sub.direct_seek_used += 1
            sub.save(update_fields=["direct_seek_used"])
            return True
        if (
            not self.subscriptions.exists()
            and self.is_subscribed
            and (not self.subscription_expires_at or self.subscription_expires_at >= timezone.now())
        ):
            return True
        if self.is_trial_period_active() and self.free_seek_quota > 0:
            self.free_seek_quota -= 1
            self.save(update_fields=["free_seek_quota"])
            return True
        return False

    def has_job_quota(self):
        """توافق قديم: يقابل رصيد فتح/التقديم على الوظائف."""
        return self.has_job_application_quota()

    def use_job_quota(self):
        """توافق قديم: يقابل خصم رصيد فتح/التقديم على الوظائف."""
        return self.use_job_application_quota()

    def can_post_job(self):
        """فحص هل يحق لصاحب العمل نشر وظيفة جديدة."""
        if self.is_superuser or self.is_staff:
            return True
        if not self.is_employer():
            return False
        if self.is_action_blocked_by_verification() or self.is_blocked_by_verification_limit("job_post"):
            return False
        settings = PlatformSettings.get_settings()
        if settings.is_free_mode_active:
            return True
        sub = self.get_active_subscription()
        if sub:
            if not sub.plan or sub.plan.job_posts_limit == 0:
                return True
            return sub.job_posts_used < sub.plan.job_posts_limit
        if self.is_trial_period_active() and self.free_posts_quota > 0:
            return True
        return self._has_pre_profile_allowance("job_post")

    def use_job_post_quota(self):
        """خصم إعلان وظيفة واحد من رصيد صاحب العمل وتسجيل إجمالي ما نشره."""
        if self.is_superuser or self.is_staff:
            return True
        if not self.is_employer():
            return False
        self.job_posts_lifetime = (self.job_posts_lifetime or 0) + 1
        update_user_fields = ["job_posts_lifetime"]
        settings = PlatformSettings.get_settings()
        if settings.is_free_mode_active:
            self.save(update_fields=update_user_fields)
            return True
        sub = self.get_active_subscription()
        if sub:
            sub.job_posts_used += 1
            sub.save(update_fields=["job_posts_used"])
            self.save(update_fields=update_user_fields)
            return True
        if self.is_trial_period_active() and self.free_posts_quota > 0:
            self.free_posts_quota -= 1
            update_user_fields.append("free_posts_quota")
            self.save(update_fields=update_user_fields)
            return True
        self.save(update_fields=update_user_fields)
        return False

    def has_full_directory_access(self):
        """وصول لدليل العمال (استعراض القائمة): مشترك، فترة تجريبية سارية، أو وضع مجاني (ما لم يُحجب بحد التوثيق)."""
        if self.is_superuser or self.is_staff:
            return True
        action = "job_open" if self.is_worker() else "profile_open"
        if self.is_blocked_by_verification_limit(action):
            return False
        settings = PlatformSettings.get_settings()
        if settings.is_free_mode_active:
            return True
        if self.get_active_subscription() is not None:
            return True
        if (
            not self.subscriptions.exists()
            and self.is_subscribed
            and (not self.subscription_expires_at or self.subscription_expires_at >= timezone.now())
        ):
            return True
        # الباقة التجريبية (الرصيد المجاني) تُعتبر فعّالة فقط ضمن مدتها الزمنية ومع بقاء رصيد
        if self.is_trial_period_active():
            if self.is_worker():
                if self.free_jobs_quota > 0 or self.free_seek_quota > 0:
                    return True
            elif self.free_posts_quota > 0 or self.free_unlocks_quota > 0:
                return True
        if self.is_worker():
            return self._has_pre_profile_allowance("job_request") or self._has_pre_profile_allowance("job_open")
        return self._has_pre_profile_allowance("profile_open")

    # ---------- فتح ملفات الأشخاص في دليل الكوادر ----------
    def get_directory_unlock_stats(self):
        """إحصائيات فتح ملفات : الحد، المستخدم، والمتبقي حسب الباقة أو التجربة."""
        settings = PlatformSettings.get_settings()
        if self.is_superuser or self.is_staff or settings.is_free_mode_active:
            return {"limit": 0, "used": 0, "remaining": None, "unlimited": True}

        sub = self.get_active_subscription()
        if sub is not None:
            if not sub.plan or sub.plan.applicant_unlocks_limit == 0:
                return {"limit": 0, "used": sub.applicant_unlocks_used, "remaining": None, "unlimited": True}
            limit = sub.plan.applicant_unlocks_limit
            used = sub.applicant_unlocks_used
            return {
                "limit": limit,
                "used": used,
                "remaining": max(0, limit - used),
                "unlimited": False,
            }

        if self.is_trial_period_active() and self.is_employer():
            remaining = self.free_unlocks_quota
            return {
                "limit": remaining,
                "used": 0,
                "remaining": remaining,
                "unlimited": False,
            }
        return {"limit": 0, "used": 0, "remaining": 0, "unlimited": False}

    def has_unlocked_worker(self, worker):
        if not worker or worker.pk == self.pk:
            return False
        return DirectoryUnlock.objects.filter(employer=self, worker=worker).exists()

    def can_unlock_worker(self, worker):
        if self.is_superuser or self.is_staff:
            return True
        if self.is_action_blocked_by_verification() or self.is_blocked_by_verification_limit("profile_open", worker):
            return False
        if PlatformSettings.get_settings().is_free_mode_active:
            return True
        if self.has_unlocked_worker(worker):
            return True
        stats = self.get_directory_unlock_stats()
        if stats.get("unlimited") or (stats.get("remaining") or 0) > 0:
            return True
        return self._has_pre_profile_allowance("profile_open", worker)

    def unlock_worker(self, worker):
        """فتح ملف كادر: يسجل الفتح مرة واحدة ويخصم من رصيد الباقة أو التجربة."""
        if self.is_superuser or self.is_staff or PlatformSettings.get_settings().is_free_mode_active:
            return True
        if self.has_unlocked_worker(worker):
            return True
        if not self.can_unlock_worker(worker):
            return False

        DirectoryUnlock.objects.get_or_create(employer=self, worker=worker)
        sub = self.get_active_subscription()
        if sub is not None and sub.plan and sub.plan.applicant_unlocks_limit > 0:
            sub.applicant_unlocks_used += 1
            sub.save(update_fields=["applicant_unlocks_used"])
        elif self.is_trial_period_active() and self.free_unlocks_quota > 0:
            self.free_unlocks_quota -= 1
            self.save(update_fields=["free_unlocks_quota"])
        return True

    def _has_pre_profile_allowance(self, action, target_obj=None):
        """هل ما زال للمستخدم رصيد مسموح من الإدارة قبل إلزامه بإكمال البيانات؟"""
        if self.is_superuser or self.is_staff or self.profile_completed or self.is_rejected_verification():
            return False
        settings = PlatformSettings.get_settings()
        if action == "job_post":
            limit = int(getattr(settings, "complete_profile_after_job_posts", 0) or 0)
            return limit > 0 and self.job_posts_lifetime < limit
        if action == "job_request":
            limit = int(getattr(settings, "complete_profile_after_job_requests", 0) or 0)
            if limit <= 0:
                return False
            return (self.job_applications.count() + self.direct_job_requests.count()) < limit
        if action == "job_open":
            limit = int(getattr(settings, "complete_profile_after_job_opens", 0) or 0)
            if limit <= 0:
                return False
            if target_obj is not None and self.job_open_records.filter(job=target_obj).exists():
                return True
            return self.job_open_records.count() < limit
        if action == "profile_open":
            if target_obj is not None and target_obj == self:
                return False
            limit = int(getattr(settings, "complete_profile_after_profile_opens", 0) or 0)
            if limit <= 0:
                return False
            if target_obj is not None and self.profile_open_records.filter(target=target_obj).exists():
                return True
            return self.profile_open_records.count() < limit
        return False

    def requires_complete_profile_for_action(self, action, target_obj=None):
        """التحقق مما إذا كان المستخدم ملزماً بإكمال بياناته بعد بلوغ الحد المحدد من الإدارة."""
        if self.is_superuser or self.is_staff or self.profile_completed:
            return False
        settings = PlatformSettings.get_settings()
        if action == "job_post":
            limit = int(getattr(settings, "complete_profile_after_job_posts", 0) or 0)
            return limit > 0 and self.job_posts_lifetime >= limit
        if action == "job_request":
            limit = int(getattr(settings, "complete_profile_after_job_requests", 0) or 0)
            if limit <= 0:
                return False
            total_requests = self.job_applications.count() + self.direct_job_requests.count()
            return total_requests >= limit
        if action == "job_open":
            limit = int(getattr(settings, "complete_profile_after_job_opens", 0) or 0)
            if limit <= 0:
                return False
            if target_obj is not None and self.job_open_records.filter(job=target_obj).exists():
                return False
            return self.job_open_records.count() >= limit
        if action == "profile_open":
            if target_obj is not None and target_obj == self:
                return False
            limit = int(getattr(settings, "complete_profile_after_profile_opens", 0) or 0)
            if limit <= 0:
                return False
            if target_obj is not None and self.profile_open_records.filter(target=target_obj).exists():
                return False
            return self.profile_open_records.count() >= limit
        return False

    def has_reached_complete_profile_limit(self):
        """هل بلغ المستخدم أي حد من حدود الاستخدام قبل إكمال البيانات؟"""
        if self.is_superuser or self.is_staff or self.profile_completed:
            return False
        actions = ["job_open", "profile_open"]
        if self.is_worker():
            actions.append("job_request")
        elif self.is_employer():
            actions.append("job_post")
        return any(self.requires_complete_profile_for_action(act) for act in actions)

    def record_opened_job(self, job):
        if self.is_authenticated and job is not None:
            JobOpenRecord.objects.get_or_create(user=self, job=job)

    def record_opened_profile(self, target_user):
        if self.is_authenticated and target_user is not None and target_user != self:
            ProfileOpenRecord.objects.get_or_create(viewer=self, target=target_user)

    # ---------- إعدادات الصلاحية المرتبطة بالباقة ----------
    def get_job_ad_validity_days(self):
        sub = self.get_active_subscription()
        if sub is not None and sub.plan is not None:
            return sub.plan.resolve_job_ad_validity_days()
        return PlatformSettings.get_settings().default_job_ad_validity_days

    def get_max_job_applicants(self):
        sub = self.get_active_subscription()
        if sub is not None and sub.plan is not None:
            return sub.plan.resolve_max_job_applicants()
        return PlatformSettings.get_settings().default_max_job_applicants

    def get_direct_seek_validity_days(self):
        sub = self.get_active_subscription()
        if sub is not None and sub.plan is not None:
            return sub.plan.resolve_direct_seek_validity_days()
        return PlatformSettings.get_settings().direct_seek_validity_days

    def get_subscription_badge(self):
        """شارة الاشتراك لعرضها في لوحة التحكم."""
        settings = PlatformSettings.get_settings()
        if settings.is_free_mode_active:
            if settings.free_mode_expires_at:
                days = settings.free_mode_remaining_days
                return {
                    "text": f"وضع المنصة المجاني ({days} يوم متبقي)",
                    "class": "badge-free-mode",
                    "is_active": True,
                    "expires_at": settings.free_mode_expires_at,
                }
            return {"text": "وضع المنصة المجاني", "class": "badge-free-mode", "is_active": True}
        sub = self.get_active_subscription()
        if sub:
            days = sub.remaining_days()
            plan_name = sub.plan.name if sub.plan else "اشتراك نشط"
            return {"text": f"{plan_name} ({days} يوم متبقي)", "class": "badge-pro", "is_active": True, "sub": sub}
        trial_active = self.is_trial_period_active()
        if self.is_worker():
            if trial_active and (self.free_jobs_quota > 0 or self.free_seek_quota > 0):
                return {
                    "text": f"فترة تجريبية ({self.free_jobs_quota} وظيفة / {self.free_seek_quota} طلب مباشر)",
                    "class": "badge-trial",
                    "is_active": True,
                }
            if not trial_active:
                return {"text": "انتهت الفترة التجريبية — اشترك الآن", "class": "badge-expired", "is_active": False}
            return {"text": "انتهت الطلبات المجانية — اشترك الآن", "class": "badge-expired", "is_active": False}
        else:
            if trial_active and (self.free_posts_quota > 0 or self.free_unlocks_quota > 0):
                return {"text": f"فترة تجريبية فعالة ({self.free_posts_quota} إعلان / {self.free_unlocks_quota} ملف)", "class": "badge-trial", "is_active": True}
            if not trial_active:
                return {"text": "انتهت الفترة التجريبية — اشترك الآن", "class": "badge-expired", "is_active": False}
            return {"text": "انتهت الإعلانات المجانية — اشترك الآن", "class": "badge-expired", "is_active": False}

    def get_subscription_details(self):
        """تفاصيل شاملة ومفصلة للاشتراك لعرضها في أعلى الشاشة وصفحة الباقات.

        تعتمد الحالة دائماً على سجل الاشتراك الفعلي وفئة المستخدم، ومفصولة تماماً بين الكوادر والمنشآت.
        """
        settings = PlatformSettings.get_settings()
        now = timezone.now()
        sub = self.get_active_subscription()

        is_free_mode = settings.is_free_mode_active
        has_sub_history = self.subscriptions.exists()
        legacy_package = bool(
            not has_sub_history
            and self.is_subscribed
            and (self.subscription_expires_at is None or self.subscription_expires_at >= now)
        )
        has_package = sub is not None or legacy_package

        trial_time_active = (not has_package) and self.is_trial_period_active()
        if self.is_worker():
            has_role_trial = trial_time_active and (self.free_jobs_quota > 0 or self.free_seek_quota > 0)
            role_type_label = "حساب كادر / باحث عن عمل"
        elif self.is_shop_owner():
            has_role_trial = trial_time_active and (self.free_posts_quota > 0 or self.free_unlocks_quota > 0)
            role_type_label = "حساب صاحب محل"
        elif self.is_institution():
            has_role_trial = trial_time_active and (self.free_posts_quota > 0 or self.free_unlocks_quota > 0)
            role_type_label = "حساب مؤسسة"
        else:
            has_role_trial = trial_time_active and (self.free_jobs_quota > 0 or self.free_posts_quota > 0)
            role_type_label = "حساب مستخدم"

        is_trial = (not is_free_mode) and (not has_package) and has_role_trial

        is_active = is_free_mode or has_package or is_trial
        account_type = "بدون اشتراك"
        plan_name = "ليس لديك باقة اشتراك"
        status_badge = "badge-expired"
        state = "free"
        expires_at = None
        remaining_days = 0

        if is_free_mode:
            account_type = "وضع مجاني شامل"
            plan_name = "وضع مجاني شامل"
            status_badge = "badge-free-mode"
            state = "free_mode"
            expires_at = settings.free_mode_expires_at
            if expires_at:
                remaining_days = max(0, (expires_at - now).days + 1)
        elif has_package:
            if sub is not None:
                plan_name = sub.plan.name if sub.plan else "باقة مميزة"
                expires_at = sub.end_date
                remaining_days = sub.remaining_days()
            else:
                plan_name = "باقة نشطة"
                expires_at = self.subscription_expires_at
                if expires_at:
                    remaining_days = max(0, (expires_at - now).days + 1)
            account_type = plan_name
            status_badge = "badge-pro"
            state = "subscribed"
        elif is_trial:
            if self.free_trial_expires_at and self.free_trial_expires_at >= now:
                account_type = "باقة تجريبية"
                plan_name = "باقة تجريبية"
                status_badge = "badge-trial"
                state = "trial"
                expires_at = self.free_trial_expires_at
                remaining_days = max(0, (expires_at - now).days + 1)
            else:
                remaining_days = 0
                is_active = False
                is_trial = False
                has_role_trial = False
                account_type = "بدون اشتراك"
                plan_name = "ليس لديك باقة اشتراك"
                status_badge = "badge-expired"
                state = "free"
        else:
            account_type = "بدون اشتراك"
            plan_name = "ليس لديك باقة اشتراك"
            status_badge = "badge-expired"
            state = "free"

        verification_blocked = self.is_blocked_by_verification_limit(
            "job_open" if self.is_worker() else "profile_open"
        )
        has_quota = bool(
            self.is_superuser
            or self.is_staff
            or ((is_free_mode or has_package or (is_trial and has_role_trial)) and not verification_blocked)
        )
        has_directory_access = bool(self.is_superuser or self.is_staff or (is_active and not verification_blocked))

        # حساب الرصيد المتبقي بدقة للاشتراك النشط (وعند انتهاء الباقة تُصفّر جميع العدادات)
        plan_job_requests_remaining = None
        plan_direct_seek_remaining = None
        plan_job_posts_remaining = None
        if sub and sub.plan:
            if sub.plan.job_requests_limit > 0:
                plan_job_requests_remaining = max(0, sub.plan.job_requests_limit - sub.job_requests_used)
            else:
                plan_job_requests_remaining = "unlimited"

            if sub.plan.direct_seek_limit > 0:
                plan_direct_seek_remaining = max(0, sub.plan.direct_seek_limit - sub.direct_seek_used)
            else:
                plan_direct_seek_remaining = "unlimited"

            if sub.plan.job_posts_limit > 0:
                plan_job_posts_remaining = max(0, sub.plan.job_posts_limit - sub.job_posts_used)
            else:
                plan_job_posts_remaining = "unlimited"

        if is_active or is_free_mode:
            unlock_stats = self.get_directory_unlock_stats() if self.is_employer() else {
                "limit": 0, "used": 0, "remaining": 0, "unlimited": False,
            }
        else:
            unlock_stats = {"limit": 0, "used": 0, "remaining": 0, "unlimited": False}

        show_trial_quotas = is_active and not has_package and not is_free_mode

        return {
            "is_active": is_active,
            "has_quota": has_quota,
            "is_free_mode": is_free_mode,
            "free_mode_expires_at": settings.free_mode_expires_at if is_free_mode else None,
            "has_package": has_package,
            "is_trial": is_trial,
            "is_trial_time_active": trial_time_active,
            "has_directory_access": has_directory_access,
            "verification_blocked": verification_blocked,
            "is_verified": self.is_verified(),
            "unlock_stats": unlock_stats,
            "state": state,
            "account_type": account_type,
            "plan_name": plan_name,
            "role_type_label": role_type_label,
            "status_badge": status_badge,
            "expires_at": expires_at,
            "remaining_days": remaining_days,
            "sub": sub,
            "free_jobs_quota": self.free_jobs_quota if (self.is_worker() and show_trial_quotas) else 0,
            "free_seek_quota": self.free_seek_quota if (self.is_worker() and show_trial_quotas) else 0,
            "free_posts_quota": self.free_posts_quota if (self.is_employer() and show_trial_quotas) else 0,
            "plan_job_requests_remaining": plan_job_requests_remaining,
            "plan_direct_seek_remaining": plan_direct_seek_remaining,
            "plan_job_posts_remaining": plan_job_posts_remaining,
        }

    def get_role_display(self):
        if self.is_superuser or self.is_staff:
            return "مدير النظام"
        if self.role == self.Roles.WORKER:
            try:
                wt = self.worker_profile.worker_type
                if wt == WorkerProfile.WorkerType.ACADEMIC:
                    return "أكاديمي"
            except Exception:
                pass
            return "صاحب مهنة"
        return dict(self.Roles.choices).get(self.role, self.role or "")

    @property
    def display_name(self):
        """الاسم المخصص للمستخدم: اسم المحل للمحل، اسم المؤسسة للمؤسسة، والاسم الكامل للشخص."""
        if self.role == self.Roles.SHOP_OWNER and hasattr(self, "shop_profile") and self.shop_profile.shop_name:
            return self.shop_profile.shop_name
        if self.role == self.Roles.INSTITUTION and hasattr(self, "institution_profile") and self.institution_profile.institution_name:
            return self.institution_profile.institution_name
        return self.full_name or self.username

    @property
    def avatar_url(self):
        """رابط الصورة الشخصية أو صورة المحل/المؤسسة إن وجدت."""
        if hasattr(self, "worker_profile") and self.worker_profile and self.worker_profile.profile_picture:
            return self.worker_profile.profile_picture.url
        if hasattr(self, "shop_profile") and self.shop_profile and self.shop_profile.shop_image:
            return self.shop_profile.shop_image.url
        if hasattr(self, "institution_profile") and self.institution_profile and self.institution_profile.institution_image:
            return self.institution_profile.institution_image.url
        return ""

    @property
    def id_image_url(self):
        """رابط صورة البطاقة الشخصية إن وجدت."""
        if hasattr(self, "worker_profile") and self.worker_profile and self.worker_profile.id_image:
            return self.worker_profile.id_image.url
        if hasattr(self, "shop_profile") and self.shop_profile and self.shop_profile.id_image:
            return self.shop_profile.id_image.url
        if hasattr(self, "institution_profile") and self.institution_profile and self.institution_profile.id_image:
            return self.institution_profile.id_image.url
        return ""

    @property
    def clean_whatsapp_digits(self):
        """رقم الواتساب مع مفتاح دولة اليمن (967) بصيغة أرقام فقط لرابط wa.me."""
        raw = (self.whatsapp or self.phone or "").strip()
        digits = "".join(c for c in raw if c.isdigit())
        if not digits:
            return ""
        # إزالة الصفر في البداية إن وجد
        digits = digits.lstrip("0")
        if not digits.startswith("967"):
            digits = "967" + digits
        return digits

    @property
    def whatsapp_url(self):
        """رابط مباشر لمحادثة الواتساب بمفتاح الدولة 967 وبدون رموز زائد أو مسافات."""
        digits = self.clean_whatsapp_digits
        if digits:
            return f"https://wa.me/{digits}"
        return ""

    class Meta:
        constraints = [
            # رقم الهاتف فريد (مع السماح بتعدد الفارغ للصفوف القديمة)
            models.UniqueConstraint(
                fields=["phone"], condition=~Q(phone=""),
                name="unique_user_phone_nonblank",
            ),
        ]

    def __str__(self):
        return f"{self.username} ({self.get_role_display()})"


class ReferralRecord(models.Model):
    """
    سجل الإحالة والترويج:
    وسيلة نشر تتيح للمستخدمين تسجيل اسم ورقم من رشحهم، والفرز حسب رقم الناشر في الإدارة،
    مع إمكانية تصفير العداد عند اكتمال العدد المطلوب ومنحه باقة اشتراك أو حذف السجلات.
    """
    referrer = models.ForeignKey(
        User,
        null=True,
        blank=True,
        on_delete=models.SET_NULL,
        related_name="referrals_made",
        verbose_name="الناشر (الحساب)",
    )
    referrer_phone = models.CharField(max_length=30, db_index=True, verbose_name="رقم هاتف الناشر  ")
    referrer_name = models.CharField(max_length=150, blank=True, verbose_name="اسم الناشر  ")
    referred_user = models.OneToOneField(
        User, on_delete=models.CASCADE, related_name="referral_record", verbose_name="المستخدم المسجل"
    )
    is_counter_reset = models.BooleanField(
        default=False, db_index=True, verbose_name="تم تصفير العداد / احتساب المكافأة"
    )
    reward_granted = models.BooleanField(default=False, verbose_name="تم تسليم الجائزة")
    reward_granted_at = models.DateTimeField(null=True, blank=True, verbose_name="تاريخ منح الجائزة / التصفير")
    reward_notes = models.CharField(max_length=255, blank=True, verbose_name="ملاحظات المكافأة (مثل اسم الباقة)")
    created_at = models.DateTimeField(auto_now_add=True, db_index=True, verbose_name="تاريخ التسجيل")

    class Meta:
        verbose_name = "سجل إحالة وترويج"
        verbose_name_plural = "سجلات الإحالات والترويج"
        ordering = ["-created_at"]

    def __str__(self):
        return f"إحالة: {self.referrer_phone} ({self.referrer_name or 'بدون اسم'}) ← {self.referred_user.display_name}"


class ShopUserManager(UserManager):
    def get_queryset(self):
        return super().get_queryset().filter(role=User.Roles.SHOP_OWNER)


class InstitutionUserManager(UserManager):
    def get_queryset(self):
        return super().get_queryset().filter(role=User.Roles.INSTITUTION)


class CraftWorkerUserManager(UserManager):
    """العمال الحرفيون/المهنيون فقط — شاشة منفصلة في الإدارة."""

    def get_queryset(self):
        return (
            super().get_queryset()
            .filter(role=User.Roles.WORKER, worker_profile__worker_type="professional")
        )


class AcademicWorkerUserManager(UserManager):
    """المتعلمون/الأكاديميون فقط — شاشة منفصلة في الإدارة."""

    def get_queryset(self):
        return (
            super().get_queryset()
            .filter(role=User.Roles.WORKER, worker_profile__worker_type="academic")
        )


class PendingVerificationUserManager(UserManager):
    def get_queryset(self):
        return super().get_queryset().filter(
            verification_status=User.VerificationStatus.PENDING,
            profile_completed=True,
        )


class ShopUser(User):
    """بروكسي لفرز أصحاب المحلات — يظهر كقسم مستقل في الإدارة (بدون جدول جديد)."""

    objects = ShopUserManager()

    class Meta:
        proxy = True
        verbose_name = "   نشاط تجاري"
        verbose_name_plural = "فرز أصحاب المحلات والأنشطة"


class InstitutionUser(User):
    """بروكسي لفرز المؤسسات التعليمية — قسم مستقل في الإدارة."""

    objects = InstitutionUserManager()

    class Meta:
        proxy = True
        verbose_name = "  مؤسسة تعليمية"
        verbose_name_plural = "فرز المؤسسات التعليمية"


class CraftWorkerUser(User):
    """بروكسي لفرز العمال الحرفيين/المهنيين — شاشة مستقلة في الإدارة."""

    objects = CraftWorkerUserManager()

    class Meta:
        proxy = True
        verbose_name = "مهني"
        verbose_name_plural = "فرز العمال  المهنيين"


class AcademicWorkerUser(User):
    """بروكسي لفرز المتعلمين/الأكاديميين — شاشة مستقلة في الإدارة."""

    objects = AcademicWorkerUserManager()

    class Meta:
        proxy = True
        verbose_name = "أكاديمي "
        verbose_name_plural = "فرز المتعلمين "


class PendingVerificationUser(User):
    """بروكسي لمركز مراجعة التوثيق — يعرض فقط الحسابات قيد المراجعة."""

    objects = PendingVerificationUserManager()

    class Meta:
        proxy = True
        verbose_name = "طلب توثيق حساب"
        verbose_name_plural = "مركز توثيق الحسابات (مراجعة واعتماد)"


# ================= بروكسيات اشتراكات المستخدمين المنفصلة في الإدارة =================

class CraftWorkerSubscriptionManager(models.Manager):
    def get_queryset(self):
        return super().get_queryset().filter(
            user__role=User.Roles.WORKER,
            user__worker_profile__worker_type="professional",
        )


class AcademicWorkerSubscriptionManager(models.Manager):
    def get_queryset(self):
        return super().get_queryset().filter(
            user__role=User.Roles.WORKER,
            user__worker_profile__worker_type="academic",
        )


class ShopSubscriptionManager(models.Manager):
    def get_queryset(self):
        return super().get_queryset().filter(user__role=User.Roles.SHOP_OWNER)


class InstitutionSubscriptionManager(models.Manager):
    def get_queryset(self):
        return super().get_queryset().filter(user__role=User.Roles.INSTITUTION)


class CraftWorkerSubscription(UserSubscription):
    """بروكسي لاشتراكات المهنيين والحرفيين — شاشة مستقلة في الإدارة."""
    objects = CraftWorkerSubscriptionManager()

    class Meta:
        proxy = True
        verbose_name = "اشتراك مهني  "
        verbose_name_plural = "اشتراكات المهنيين "


class AcademicWorkerSubscription(UserSubscription):
    """بروكسي لاشتراكات الأكاديميين والمعلمين — شاشة مستقلة في الإدارة."""
    objects = AcademicWorkerSubscriptionManager()

    class Meta:
        proxy = True
        verbose_name = "اشتراك أكاديمي"
        verbose_name_plural = "اشتراكات الأكاديميين"


class ShopSubscription(UserSubscription):
    """بروكسي لاشتراكات أصحاب المحلات — شاشة مستقلة في الإدارة."""
    objects = ShopSubscriptionManager()

    class Meta:
        proxy = True
        verbose_name = "اشتراك صاحب محل"
        verbose_name_plural = "اشتراكات أصحاب المحلات"


class InstitutionSubscription(UserSubscription):
    """بروكسي لاشتراكات المؤسسات التعليمية — شاشة مستقلة في الإدارة."""
    objects = InstitutionSubscriptionManager()

    class Meta:
        proxy = True
        verbose_name = "اشتراك مؤسسة تعليمية"
        verbose_name_plural = "اشتراكات المؤسسات التعليمية"


class ProfessionCategory(models.Model):
    name = models.CharField(max_length=100, unique=True, verbose_name="اسم الفئة")
    is_active = models.BooleanField(default=True, verbose_name="مفعّلة")
    created_at = models.DateTimeField(auto_now_add=True)

    class Meta:
        ordering = ["name"]
        verbose_name = "فئة مهنة"
        verbose_name_plural = "فئات المهن"

    def __str__(self):
        return self.name


class Profession(models.Model):
    """المهن والحرف — يدخلها الأدمن من لوحة التحكم وتظهر في فورم التسجيل والبحث."""

    code = models.CharField(max_length=30, unique=True, blank=True, verbose_name="الرمز ")
    name = models.CharField(max_length=100, unique=True, verbose_name="اسم المهنة")
    category = models.ForeignKey(ProfessionCategory, on_delete=models.SET_NULL, null=True, blank=True, related_name="professions", verbose_name="الفئة")
    icon = models.CharField(max_length=10, blank=True, default="", verbose_name="أيقونة")
    is_active = models.BooleanField(default=True, db_index=True, verbose_name="مفعّلة")
    is_any_job = models.BooleanField(default=False, verbose_name="أي عمل (يربط بعدة مهن)")
    created_at = models.DateTimeField(auto_now_add=True)

    class Meta:
        ordering = ["name"]
        verbose_name = "مهنة"
        verbose_name_plural = "المهن والحرف"

    def __str__(self):
        return f"{self.icon} {self.name}".strip() if self.icon else self.name

    def save(self, *args, **kwargs):
        if not self.code:
            import uuid
            self.code = f"prof_{uuid.uuid4().hex[:12]}"
        super().save(*args, **kwargs)


class College(models.Model):
    """الكليات (ثابتة) — طب، هندسة، علوم إدارية، تربية."""
    name = models.CharField(max_length=100, unique=True, verbose_name="اسم الكلية")
    is_active = models.BooleanField(default=True, verbose_name="مفعّلة")
    created_at = models.DateTimeField(auto_now_add=True)

    class Meta:
        ordering = ["name"]
        verbose_name = "كلية"
        verbose_name_plural = "الكليات"

    def __str__(self):
        return self.name


class Specialization(models.Model):
    """التخصصات الأكاديمية والعلمية — تدخلها الإدارة وتظهر في فورم تسجيل الأكاديمي."""

    code = models.CharField(max_length=30, unique=True, blank=True, verbose_name="الرمز (للتوافق)")
    name = models.CharField(max_length=100, unique=True, verbose_name="اسم التخصص")
    college = models.ForeignKey(College, on_delete=models.SET_NULL, null=True, blank=True, related_name="specializations", verbose_name="الكلية")
    icon = models.CharField(max_length=10, blank=True, default="", verbose_name="أيقونة")
    is_active = models.BooleanField(default=True, db_index=True, verbose_name="مفعّل")
    created_at = models.DateTimeField(auto_now_add=True)

    class Meta:
        ordering = ["name"]
        verbose_name = "تخصص أكاديمي"
        verbose_name_plural = "التخصصات الأكاديمية"

    def __str__(self):
        return f"{self.icon} {self.name}".strip() if self.icon else self.name

    def save(self, *args, **kwargs):
        if not self.code:
            import uuid
            self.code = f"spec_{uuid.uuid4().hex[:12]}"
        super().save(*args, **kwargs)


def convert_specialization_to_skill(spec, target_specializations):
    """تحويل سجل مصنّف خطأً كتخصص إلى مهارة تنتمي للتخصص/التخصصات الصحيحة مع نقل كل الارتباطات."""
    target_specs = [s for s in target_specializations if s.pk != spec.pk]
    primary_target = target_specs[0] if target_specs else None

    with transaction.atomic():
        skill = Skill.objects.filter(name__iexact=spec.name).first()
        if skill is None:
            skill = Skill.objects.create(
                name=spec.name,
                icon=spec.icon or "",
                is_active=spec.is_active,
            )
        if target_specs:
            skill.specializations.add(*target_specs)

        # نقل المهارة والربط للأكاديميين المسجلين على هذا التخصص
        for wp in WorkerProfile.objects.filter(Q(spec_main=spec) | Q(spec_second=spec)):
            wp.skills.add(skill)
            update_fields = []
            if wp.spec_main_id == spec.pk:
                wp.spec_main = primary_target
                update_fields.append("spec_main")
            if wp.spec_second_id == spec.pk:
                if primary_target and wp.spec_main_id != primary_target.pk:
                    wp.spec_second = primary_target
                else:
                    wp.spec_second = None
                update_fields.append("spec_second")
            if update_fields:
                wp.save(update_fields=update_fields)

        # نقل ارتباطات الأدوار الوظيفية (ActivityRole)
        for role in ActivityRole.objects.filter(Q(specialization=spec) | Q(specializations=spec)).distinct():
            role.skills.add(skill)
            if not role.skill_id:
                ActivityRole.objects.filter(pk=role.pk).update(skill=skill)
            role.specializations.remove(spec)
            if target_specs:
                role.specializations.add(*target_specs)
            if role.specialization_id == spec.pk:
                ActivityRole.objects.filter(pk=role.pk).update(specialization=primary_target)

        # نقل أي مهارات أخرى كانت مرتبطة بهذا السجل إلى التخصصات الهدف
        for linked_skill in list(spec.skills.all()):
            if target_specs:
                linked_skill.specializations.add(*target_specs)
            linked_skill.specializations.remove(spec)

        spec.delete()

    cache.delete("admin_dashboard_metrics")
    return skill


class Skill(models.Model):
    """المهارات الفرعية — تدخلها الإدارة وتستخدم لربط العامل بالوظائف (مثل LinkedIn)."""

    class DisplayMode(models.TextChoices):
        NORMAL     = "normal",    "عادي (chip قابل للتحديد)"
        QUESTION   = "question",  "سؤال مع اختيارات (كل اختيار = مهنة فرعية)"
        STANDALONE = "standalone","مهارة منفردة في شاشتها الخاصة"

    code = models.CharField(max_length=30, unique=True, blank=True, verbose_name="الرمز")
    name = models.CharField(max_length=100, unique=True, verbose_name="اسم المهارة")
    icon = models.CharField(max_length=10, blank=True, default="", verbose_name="أيقونة")
    question = models.CharField(max_length=255, blank=True, default="", verbose_name="سؤال (اختياري)")
    options = models.TextField(blank=True, default="", verbose_name="خيارات نصية (كل خيار في سطر — للعرض فقط بدون ربط)")
    display_mode = models.CharField(
        max_length=20,
        choices=DisplayMode.choices,
        default=DisplayMode.NORMAL,
        verbose_name="نمط العرض",
        help_text="عادي: chip • سؤال مع اختيارات: كل خيار يمثل مهنة فرعية • منفردة: تظهر في شاشة خاصة بها",
    )
    page_index = models.PositiveSmallIntegerField(
        default=1,
        verbose_name="رقم صفحة عرض المهارات",
        help_text="رقم الصفحة التي تُعرض فيها المهارة (1، 2، 3...). يُستخدم لتقسيم المهارات بين صفحات متعددة داخل نفس الشاشة.",
    )
    specializations = models.ManyToManyField(Specialization, blank=True, related_name="skills", verbose_name="التخصصات")
    professions = models.ManyToManyField("Profession", blank=True, related_name="skills", verbose_name="المهن المرتبطة")
    is_active = models.BooleanField(default=True, db_index=True, verbose_name="مفعّلة")
    created_at = models.DateTimeField(auto_now_add=True)
    updated_at = models.DateTimeField(auto_now=True, verbose_name="تاريخ آخر تحديث")

    class Meta:
        ordering = ["page_index", "name"]
        verbose_name = "مهارة"
        verbose_name_plural = "المهارات"

    def __str__(self):
        return f"{self.icon} {self.name}".strip() if self.icon else self.name

    @property
    def display_name(self):
        """اسم المهارة للعرض — للمهارة المركبة (سؤال) نعرض اسم الخيارات المختارة."""
        return self.name

    def save(self, *args, **kwargs):
        is_existing = bool(self.pk)
        if not self.code:
            import uuid
            self.code = f"skill_{uuid.uuid4().hex[:12]}"
        super().save(*args, **kwargs)
        if is_existing and not self.code.startswith("opt_") and self.skill_options.exists():
            self.sync_option_skills()

    def sync_option_skills(self):
        """مزامنة جميع خيارات هذه المهارة كمهارات منفصلة في قاعدة البيانات."""
        for opt in self.skill_options.all():
            opt.sync_separate_skill()


class SkillOption(models.Model):
    """خيارات المهارة من نوع 'سؤال' — كل خيار يُعدّ مهنة فرعية مستقلة بذاتها."""

    skill = models.ForeignKey(
        Skill,
        on_delete=models.CASCADE,
        related_name="skill_options",
        verbose_name="المهارة",
    )
    label = models.CharField(max_length=150, verbose_name="نص الاختيار (اسم المهنة الفرعية)")
    icon = models.CharField(max_length=10, blank=True, default="", verbose_name="أيقونة")
    order = models.PositiveSmallIntegerField(default=0, verbose_name="ترتيب")

    class Meta:
        ordering = ["order", "id"]
        verbose_name = "خيار مهارة (مهنة فرعية)"
        verbose_name_plural = "خيارات المهارات (مهن فرعية)"

    def __str__(self):
        return f"{self.icon} {self.label}".strip() if self.icon else self.label

    def sync_separate_skill(self):
        """حفظ خيار المهارة كمهارة منفصلة في جدول المهارات باسم (نص المهارة — الخيار)."""
        if not self.pk or not self.skill_id:
            return None
        parent = self.skill
        label = (self.label or "").strip()
        if not label:
            return None
        full_name = f"{parent.name} — {label}"[:100]
        opt_code = f"opt_{self.pk}"
        icon = self.icon or parent.icon or ""

        skill = Skill.objects.filter(code=opt_code).first()
        if skill is None:
            skill = Skill.objects.filter(name=full_name).first()

        if skill is None:
            skill = Skill(
                code=opt_code,
                name=full_name,
                icon=icon,
                display_mode=Skill.DisplayMode.NORMAL,
                is_active=parent.is_active,
            )
            skill.save()
        else:
            changed = False
            if skill.code != opt_code and not Skill.objects.filter(code=opt_code).exclude(pk=skill.pk).exists():
                skill.code = opt_code
                changed = True
            if skill.name != full_name and not Skill.objects.filter(name=full_name).exclude(pk=skill.pk).exists():
                skill.name = full_name
                changed = True
            if skill.icon != icon:
                skill.icon = icon
                changed = True
            if skill.is_active != parent.is_active:
                skill.is_active = parent.is_active
                changed = True
            if skill.display_mode != Skill.DisplayMode.NORMAL:
                skill.display_mode = Skill.DisplayMode.NORMAL
                changed = True
            if changed:
                skill.save()

        spec_ids = list(parent.specializations.values_list("pk", flat=True))
        prof_ids = list(parent.professions.values_list("pk", flat=True))
        skill.specializations.set(spec_ids)
        skill.professions.set(prof_ids)
        return skill

    def save(self, *args, **kwargs):
        super().save(*args, **kwargs)
        self.sync_separate_skill()

    def delete(self, *args, **kwargs):
        opt_code = f"opt_{self.pk}"
        super().delete(*args, **kwargs)
        Skill.objects.filter(code=opt_code).delete()


class ShopActivityCategory(models.Model):
    name = models.CharField(max_length=100, unique=True, verbose_name="اسم الفئة")
    is_active = models.BooleanField(default=True, verbose_name="مفعّلة")
    created_at = models.DateTimeField(auto_now_add=True)

    class Meta:
        ordering = ["name"]
        verbose_name = "فئة نشاط تجاري"
        verbose_name_plural = "فئات الأنشطة التجارية"

    def __str__(self):
        return self.name


class ShopActivity(models.Model):
    """أنواع الأنشطة التجارية — يدخلها الأدمن وتظهر في فورم تسجيل المحل وطلب الوظائف."""

    name = models.CharField(max_length=150, unique=True, verbose_name="اسم النشاط")
    category = models.ForeignKey(ShopActivityCategory, on_delete=models.SET_NULL, null=True, blank=True, related_name="activities", verbose_name="الفئة")
    icon = models.CharField(max_length=20, blank=True, default="", verbose_name="أيقونة النشاط")
    description = models.CharField(max_length=255, blank=True, default="", verbose_name="وصف مختصر للنشاط")
    is_active = models.BooleanField(default=True, db_index=True, verbose_name="مفعّل")
    created_at = models.DateTimeField(auto_now_add=True)

    class Meta:
        ordering = ["name"]
        verbose_name = "نشاط تجاري"
        verbose_name_plural = "الأنشطة التجارية"

    def __str__(self):
        return f"{self.icon} {self.name}".strip() if self.icon else self.name

    def active_roles(self):
        return self.roles.filter(is_active=True)

    def all_active_roles(self):
        """كل الوظائف الفرعية المفعّلة المرتبطة بالنشاط أو بفئته (مفرد + متعدد + روابط مخصصة)."""
        q = Q(activity=self) | Q(activities=self) | Q(activity_links__activity=self)
        if self.category_id:
            q |= Q(activity_categories__id=self.category_id)
        return ActivityRole.objects.filter(Q(is_active=True) & q).distinct()


class ActivityRole(models.Model):
    """الوظائف الفرعية: إما تابعة لنشاط تجاري (محلات) أو لنوع مؤسسة تعليمية (مدارس/جامعات...).

    - الأدمن يعرّف لكل نوع مؤسسة وظائفه الفرعية (معلم رياضيات، محاسب، حارس...).
    - علامة (تدريس) تحدد هل تظهر فورم التدريس (الحصص ومدة المحاضرة) عند نشر الوظيفة.
    """

    activity = models.ForeignKey(
        ShopActivity,
        on_delete=models.CASCADE,
        null=True,
        blank=True,
        related_name="roles",
        verbose_name="النشاط التجاري التابع له",
    )
    activities = models.ManyToManyField(
        ShopActivity,
        blank=True,
        related_name="roles_m2m",
        verbose_name="الأنشطة التجارية (متعدد)",
    )
    activity_categories = models.ManyToManyField(
        ShopActivityCategory,
        blank=True,
        related_name="roles",
        verbose_name="فئات الأنشطة التجارية (متعدد)",
        help_text="ربط الوظيفة بفئة نشاط كاملة فيأخذها كل نشاط ومحل مسجل ضمن الفئة.",
    )
    shops = models.ManyToManyField(
        "ShopProfile",
        blank=True,
        related_name="roles",
        verbose_name="المحلات المرتبطة بالوظيفة",
        help_text="وظيفة فرعية واحدة يمكن ربطها بعدة محلات.",
    )
    institutions = models.ManyToManyField(
        "InstitutionProfile",
        blank=True,
        related_name="roles",
        verbose_name="المؤسسات المرتبطة بالوظيفة",
        help_text="وظيفة فرعية واحدة يمكن ربطها بعدة مؤسسات.",
    )
    institution_type = models.ForeignKey(
        "InstitutionType",
        on_delete=models.CASCADE,
        null=True,
        blank=True,
        related_name="roles",
        verbose_name="نوع المؤسسة التعليمية التابع لها",
    )
    institution_types = models.ManyToManyField(
        "InstitutionType",
        blank=True,
        related_name="roles_m2m",
        verbose_name="أنواع المؤسسات (متعدد)",
    )
    name = models.CharField(max_length=150, verbose_name="اسم الوظيفة الفرعية")
    icon = models.CharField(max_length=20, blank=True, default="", verbose_name="أيقونة")
    description = models.CharField(max_length=255, blank=True, default="", verbose_name="وصف موجز للوظيفة")
    specialization = models.ForeignKey(
        "Specialization", on_delete=models.SET_NULL, null=True, blank=True,
        related_name="activity_roles", verbose_name="التخصص المرتبط ",
    )
    profession = models.ForeignKey(
        "Profession", on_delete=models.SET_NULL, null=True, blank=True,
        related_name="activity_roles", verbose_name="المهنة المرتبطة ",
    )
    skill = models.ForeignKey(
        "Skill", on_delete=models.SET_NULL, null=True, blank=True,
        related_name="activity_roles", verbose_name="المهارة المرتبطة ",
    )
    professions = models.ManyToManyField(
        "Profession",
        blank=True,
        related_name="linked_roles",
        verbose_name="المهن المرتبطة (متعدد)",
        help_text="يمكن ربط الوظيفة الفرعية بأكثر من مهنة، فتصل إعلاناتها لكل أصحاب هذه المهن.",
    )
    specializations = models.ManyToManyField(
        "Specialization",
        blank=True,
        related_name="linked_roles",
        verbose_name="التخصصات المرتبطة (متعدد)",
        help_text="يمكن ربط الوظيفة الفرعية بأكثر من تخصص أكاديمي، فتصل إعلاناتها لكل الأكاديميين المناسبين.",
    )
    skills = models.ManyToManyField(
        "Skill",
        blank=True,
        related_name="linked_roles",
        verbose_name="المهارات المرتبطة (متعدد)",
        help_text="يمكن ربط الوظيفة الفرعية بأكثر من مهارة.",
    )
    skill_options = models.ManyToManyField(
        "SkillOption",
        blank=True,
        related_name="linked_roles",
        verbose_name="خيارات المهارات المرتبطة (منفصلة)",
        help_text="ربط خيارات منفصلة لمهارات من نوع 'سؤال' بهذه الوظيفة الفرعية.",
    )
    is_academic = models.BooleanField(
        default=False,
        verbose_name="وظيفة أكاديمية ",
        help_text="تظهر أيضاً كفرصة للمتعلمين والأكاديميين عند التقديم والبحث.",
    )
    is_teaching = models.BooleanField(
        default=False,
        db_index=True,
        verbose_name="وظيفة تدريسية",
        help_text="تفعيله يجعل فورم نشر الوظيفة يطلب عدد الحصص بالأسبوع ومدة الحصة (معلم/محاضر فقط).",
    )
    is_active = models.BooleanField(default=True, db_index=True, verbose_name="مفعّلة")
    created_at = models.DateTimeField(auto_now_add=True)
    updated_at = models.DateTimeField(auto_now=True, verbose_name="تاريخ آخر تحديث")

    class Meta:
        ordering = ["activity", "institution_type", "name"]
        verbose_name = "وظيفة فرعية لنشاط"
        verbose_name_plural = "الوظائف الفرعية للأنشطة والمؤسسات"
        constraints = [
            models.UniqueConstraint(fields=["activity", "name"], name="unique_activity_role"),
            models.UniqueConstraint(fields=["institution_type", "name"], name="unique_institution_role"),
        ]

    def __str__(self):
        icon_part = f"{self.icon} " if self.icon else ""
        return f"{icon_part}{self.name}"

    def clean(self):
        super().clean()

    def owner_name(self):
        parts = []
        if self.activity_id and self.activity:
            parts.append(self.activity.name)
        if self.institution_type_id and self.institution_type:
            parts.append(self.institution_type.name)
        if not parts and self.pk:
            for c in self.activity_categories.all()[:2]:
                parts.append(f"فئة: {c.name}")
            for a in self.activities.all()[:2]:
                parts.append(a.name)
            for it in self.institution_types.all()[:2]:
                parts.append(it.name)
        return " • ".join(parts) if parts else "—"

    def save(self, *args, **kwargs):
        super().save(*args, **kwargs)
        self.sync_profession_or_specialization()
        self.sync_entity_links()

    def sync_entity_links(self):
        """مزامنة الروابط المفردة القديمة مع جداول الربط المخصصة (بالـ ID)."""
        if not self.pk:
            return
        if self.activity_id:
            ActivityRoleActivityLink.objects.get_or_create(role_id=self.pk, activity_id=self.activity_id)
        if self.institution_type_id:
            ActivityRoleInstitutionTypeLink.objects.get_or_create(
                role_id=self.pk, institution_type_id=self.institution_type_id
            )

    @property
    def display_name(self):
        """الاسم المعروض في السياق الحالي (الاسم المخصص إن وُجد، وإلا الافتراضي)."""
        return getattr(self, "_contextual_name", None) or self.name

    def get_display_name(self, *, shop=None, activity=None, institution=None, institution_type=None):
        """جلب اسم الوظيفة الفرعية المخصص لمحل أو نشاط أو مؤسسة معينة، أو الاسم الافتراضي."""
        if shop is not None:
            shop_id = getattr(shop, "pk", shop)
            link = ActivityRoleShopLink.objects.filter(role_id=self.pk, shop_id=shop_id).values_list("custom_name", flat=True).first()
            if link:
                return link
            if activity is None:
                activity = getattr(shop, "activity_id", None)
        if activity is not None:
            act_id = getattr(activity, "pk", activity)
            link = ActivityRoleActivityLink.objects.filter(role_id=self.pk, activity_id=act_id).values_list("custom_name", flat=True).first()
            if link:
                return link
        if institution is not None:
            inst_id = getattr(institution, "pk", institution)
            link = ActivityRoleInstitutionLink.objects.filter(role_id=self.pk, institution_id=inst_id).values_list("custom_name", flat=True).first()
            if link:
                return link
            if institution_type is None:
                institution_type = getattr(institution, "institution_type_id", None)
        if institution_type is not None:
            it_id = getattr(institution_type, "pk", institution_type)
            link = ActivityRoleInstitutionTypeLink.objects.filter(role_id=self.pk, institution_type_id=it_id).values_list("custom_name", flat=True).first()
            if link:
                return link
        return self.name

    @classmethod
    def attach_display_names(cls, roles, *, shop=None, activity=None, institution=None, institution_type=None):
        """تعيين الاسم المخصص (`_contextual_name`) لقائمة وظائف باستعلام واحد فقط لكل مستوى."""
        roles_list = list(roles)
        if not roles_list:
            return roles_list
        role_ids = [r.pk for r in roles_list if getattr(r, "pk", None)]
        if not role_ids:
            return roles_list

        name_map = {}
        if institution_type is None and institution is not None:
            institution_type = getattr(institution, "institution_type_id", None)
        if institution_type is not None:
            it_id = getattr(institution_type, "pk", institution_type)
            for rid, cname in ActivityRoleInstitutionTypeLink.objects.filter(
                role_id__in=role_ids, institution_type_id=it_id
            ).exclude(custom_name="").values_list("role_id", "custom_name"):
                name_map[rid] = cname
        if institution is not None:
            inst_id = getattr(institution, "pk", institution)
            for rid, cname in ActivityRoleInstitutionLink.objects.filter(
                role_id__in=role_ids, institution_id=inst_id
            ).exclude(custom_name="").values_list("role_id", "custom_name"):
                name_map[rid] = cname

        if activity is None and shop is not None:
            activity = getattr(shop, "activity_id", None)
        if activity is not None:
            act_id = getattr(activity, "pk", activity)
            for rid, cname in ActivityRoleActivityLink.objects.filter(
                role_id__in=role_ids, activity_id=act_id
            ).exclude(custom_name="").values_list("role_id", "custom_name"):
                name_map[rid] = cname
        if shop is not None:
            shop_id = getattr(shop, "pk", shop)
            for rid, cname in ActivityRoleShopLink.objects.filter(
                role_id__in=role_ids, shop_id=shop_id
            ).exclude(custom_name="").values_list("role_id", "custom_name"):
                name_map[rid] = cname

        for r in roles_list:
            r._contextual_name = name_map.get(r.pk) or r.name
        return roles_list

    def sync_profession_or_specialization(self):
        """مزامنة تلقائية: يضمن وجود مهنة أو تخصص لكل وظيفة فرعية وربطها به،
        حتى لا يذهب أي إعلان سدى ويصل لأصحاب المهن/التخصصات المناسبين."""
        role_name = (self.name or "").strip()
        if not role_name:
            return

        import uuid
        if self.is_academic:
            spec = Specialization.objects.filter(name__iexact=role_name).first()
            if spec is not None:
                if not self.specialization_id:
                    ActivityRole.objects.filter(pk=self.pk).update(specialization=spec)
                    self.specialization = spec
                self.specializations.add(spec)
            skill = Skill.objects.filter(name__iexact=role_name).first()
            if skill is not None:
                if not self.skill_id:
                    ActivityRole.objects.filter(pk=self.pk).update(skill=skill)
                    self.skill = skill
                self.skills.add(skill)
        else:
            prof = Profession.objects.filter(name__iexact=role_name).first()
            if prof is None:
                prof = Profession.objects.create(
                    name=role_name,
                    icon=self.icon or "",
                    is_active=True,
                    code=f"prof_{uuid.uuid4().hex[:12]}",
                )
            if not self.profession_id:
                ActivityRole.objects.filter(pk=self.pk).update(profession=prof)
                self.profession = prof
            self.professions.add(prof)

    def linked_profession_objs(self):
        """كل المهن المرتبطة: الحقل المفرد القديم + الربط المتعدد، دون تكرار."""
        items = list(self.professions.all())
        if self.profession_id and self.profession:
            if all(p.pk != self.profession_id for p in items):
                items.insert(0, self.profession)
        return items

    def linked_specialization_objs(self):
        """كل التخصصات المرتبطة: الحقل المفرد القديم + الربط المتعدد، دون تكرار."""
        items = list(self.specializations.all())
        if self.specialization_id and self.specialization:
            if all(s.pk != self.specialization_id for s in items):
                items.insert(0, self.specialization)
        return items

    def linked_skill_objs(self):
        """كل المهارات المرتبطة: الحقل المفرد القديم + الربط المتعدد، دون تكرار."""
        items = list(self.skills.all())
        if self.skill_id and self.skill:
            if all(s.pk != self.skill_id for s in items):
                items.insert(0, self.skill)
        return items

    @property
    def has_any_link(self):
        """هل الوظيفة الفرعية مرتبطة بمهنة أو تخصص أو مهارة واحدة على الأقل؟"""
        if self.profession_id or self.specialization_id or self.skill_id:
            return True
        return bool(
            self.professions.exists()
            or self.specializations.exists()
            or self.skills.exists()
        )


class InstitutionType(models.Model):
    """أنواع المؤسسات والجهات التعليمية (جامعة، مدرسة، معهد، أكاديمية...) — يديرها الأدمن في قاعدة البيانات."""

    name = models.CharField(max_length=150, unique=True, verbose_name="نوع الجهة التعليمية")
    icon = models.CharField(max_length=10, blank=True, default="", verbose_name="أيقونة")
    is_active = models.BooleanField(default=True, db_index=True, verbose_name="مفعّل")
    created_at = models.DateTimeField(auto_now_add=True)

    class Meta:
        ordering = ["name"]
        verbose_name = "نوع جهة تعليمية"
        verbose_name_plural = "أنواع الجهات التعليمية"

    def __str__(self):
        return f"{self.icon} {self.name}".strip() if self.icon else self.name

    def active_roles(self):
        return self.roles.filter(is_active=True)

    def all_active_roles(self):
        """كل الوظائف الفرعية المفعّلة المرتبطة بنوع المؤسسة (مفرد + متعدد + روابط مخصصة)."""
        return ActivityRole.objects.filter(
            Q(is_active=True)
            & (
                Q(institution_type=self)
                | Q(institution_types=self)
                | Q(institution_type_links__institution_type=self)
            )
        ).distinct()


class WorkerProfile(models.Model):
    """بروفايل العامل - يظهر لأصحاب المحلات والمؤسسات"""

    class HeardSource(models.TextChoices):
        FRIEND = "friend", "صديق / قريب"
        SOCIAL = "social", "وسائل التواصل"
        PASSING_AD = "passing_ad", "إعلان عابر"
        GOOGLE = "google", "بحث في جوجل"
        SHOP_REFERRAL = "shop_referral", "صاحب محل رشّحني"
        OTHER = "other", "طريقة أخرى"

    class WorkerType(models.TextChoices):
        PROFESSIONAL = "professional", "صاحب مهنة"
        ACADEMIC = "academic", "أكاديمي"

    class Gender(models.TextChoices):
        MALE = "male", "ذكر"
        FEMALE = "female", "أنثى"

    class MaritalStatus(models.TextChoices):
        SINGLE = "single", "أعزب / عزباء"
        MARRIED = "married", "متزوج / متزوجة"
        DIVORCED = "divorced", "مطلق / مطلقة"
        WIDOWED = "widowed", "أرمل / أرملة"

    user = models.OneToOneField(User, on_delete=models.CASCADE, related_name="worker_profile")
    # نوع المتقدم — يحدد أي بيانات تظهر له
    worker_type = models.CharField(
        max_length=20, choices=WorkerType.choices, default=WorkerType.PROFESSIONAL,
        verbose_name="نوع المتقدم", db_index=True,
    )
    gender = models.CharField(
        max_length=10, choices=Gender.choices, default="", blank=True, db_index=True,
        verbose_name="الجنس",
    )
    DEGREE_CHOICES = [("bachelor", "بكالوريوس"), ("diploma", "دبلوم")]
    degree = models.CharField(max_length=20, choices=DEGREE_CHOICES, blank=True, default="", verbose_name="المرحلة")
    spec_main = models.ForeignKey(
        Specialization, on_delete=models.SET_NULL, null=True, blank=True,
        related_name="primary_academics", verbose_name="التخصص الأساسي",
    )
    spec_second = models.ForeignKey(
        Specialization, on_delete=models.SET_NULL, null=True, blank=True,
        related_name="secondary_academics", verbose_name="تخصص أخر ",
    )
    university = models.CharField(max_length=150, default="", blank=True, verbose_name="الجامعة")
    is_studying = models.BooleanField(default=False, verbose_name="مازلت أدرس")
    graduation_year = models.PositiveIntegerField(null=True, blank=True, verbose_name="سنة التخرج")
    cv_file = models.FileField(upload_to="worker_cvs/", blank=True, verbose_name="السيرة الذاتية (PDF)")

    # المهن — تُدار من قاعدة البيانات (موديل Profession) بواسطة الأدمن
    profession = models.ForeignKey(
        Profession, on_delete=models.SET_NULL, null=True, blank=True,
        related_name="primary_workers", verbose_name="المهنة الرئيسية",
    )
    profession_2 = models.ForeignKey(
        Profession, on_delete=models.SET_NULL, null=True, blank=True,
        related_name="secondary_workers", verbose_name="مهنةاخرى ",
    )
    profession_3 = models.ForeignKey(
        Profession, on_delete=models.SET_NULL, null=True, blank=True,
        related_name="third_workers", verbose_name="مهنةاخرى",
    )
    experience_years = models.PositiveIntegerField(default=0, blank=True, verbose_name="سنوات الخبرة")
    skills = models.ManyToManyField("Skill", blank=True, related_name="workers", verbose_name="المهارات (فرعية)")
    skill_answers = models.JSONField(default=dict, blank=True, verbose_name="إجابات المهارات (نص)")
    skills_last_saved_at = models.DateTimeField(
        null=True, blank=True,
        verbose_name="تاريخ آخر حفظ للمهارات",
        help_text="يُستخدم لتحديد ما إذا كانت هناك مهارات جديدة أضيفت للتخصص بعد آخر حفظ.",
    )
    onboarding_skills_prompt_dismissed = models.BooleanField(
        default=False,
        verbose_name="تم إخفاء بطاقة المهن والمهارات",
        help_text="يُفعّل تلقائياً بمجرد فتح شاشة إدخال المهن والمهارات أو تخطيها أو حفظها.",
    )
    bio = models.TextField(blank=True, verbose_name="نبذة تعريفية")
    notes = models.TextField(
        blank=True, verbose_name="ملاحظات إضافية",
        help_text="إن لم تجد مهنتك في القائمة اختر «مهنة أخرى» واكتب اسم مهنتك هنا.",
    )
    daily_rate = models.DecimalField(max_digits=10, decimal_places=2, null=True, blank=True, verbose_name="الأجر اليومي المتوقع")

    # الهوية والتوثيق (الافتراضات للصفوف القديمة فقط — الفورم الجديد يلزم بها)
    national_id = models.CharField(max_length=20, default="", blank=True, verbose_name="رقم البطاقة الشخصية", db_index=True)
    id_image = models.ImageField(upload_to="worker_ids/", blank=True, verbose_name="صورة البطاقة الشخصية")
    profile_picture = models.ImageField(upload_to="worker_photos/", blank=True, verbose_name="الصورة الشخصية")
    how_heard = models.CharField(max_length=50, choices=HeardSource.choices, default=HeardSource.OTHER, blank=True, verbose_name="كيف تعرفت على المنصة؟")
    discovery_source = models.ForeignKey(
        PlatformDiscoverySource,
        on_delete=models.SET_NULL,
        null=True,
        blank=True,
        related_name="worker_profiles",
        verbose_name="وسيلة التعرف على المنصة",
    )

    # بيانات إضافية مهمة
    district = models.CharField(max_length=100, blank=True, verbose_name="المديرية")
    age = models.PositiveIntegerField(null=True, blank=True, verbose_name="العمر")
    marital_status = models.CharField(
        max_length=20,
        choices=MaritalStatus.choices,
        blank=True,
        default="",
        verbose_name="الحالة الاجتماعية",
    )
    current_residence = models.CharField(
        max_length=150,
        blank=True,
        default="",
        verbose_name="السكن الحالي",
    )

    class Meta:
        constraints = [
            # رقم البطاقة فريد (مع السماح بتعدد الفارغ للصفوف القديمة)
            models.UniqueConstraint(
                fields=["national_id"], condition=~Q(national_id=""),
                name="unique_worker_national_id",
            ),
        ]

    def __str__(self):
        if self.worker_type == self.WorkerType.ACADEMIC and self.spec_main:
            return f"{self.user.username} - {self.spec_main.name}"
        if self.profession_id and self.profession:
            return f"{self.user.username} - {self.profession.name}"
        return f"{self.user.username} - {self.get_worker_type_display()}"

    def is_professional(self):
        return self.worker_type == self.WorkerType.PROFESSIONAL

    def is_academic(self):
        return self.worker_type == self.WorkerType.ACADEMIC

    def gender_display(self):
        """عرض الجنس — «غير محدد» للحسابات القديمة المسجلة قبل إضافة الحقل."""
        if self.gender == self.Gender.MALE:
            return "ذكر"
        if self.gender == self.Gender.FEMALE:
            return "أنثى"
        return "غير محدد"

    def all_professions(self):
        """قائمة المهن (الرئيسية أولاً) للعرض — فارغة للحسابات الأكاديمية."""
        profs = []
        for p in (self.profession, self.profession_2, self.profession_3):
            if p:
                profs.append(str(p))
        return profs

    def get_skills_with_matching_labels(self):
        """
        إرجاع مهارات العامل مع التخصصات أو المهن التي تطابق هذا الحساب فقط،
        وليس كل التخصصات أو المهن التي تنتمي لها المهارة بشكل عام.
        """
        user_spec_ids = set()
        if self.spec_main_id:
            user_spec_ids.add(self.spec_main_id)
        if self.spec_second_id:
            user_spec_ids.add(self.spec_second_id)

        user_prof_ids = set()
        for p_id in (self.profession_id, self.profession_2_id, self.profession_3_id):
            if p_id:
                user_prof_ids.add(p_id)

        result = []
        skills = self.skills.prefetch_related("specializations", "professions", "skill_options").all()
        saved_answers = self.skill_answers or {}

        # خريطة عكسية: اسم الخيار المختار -> اسم المهارة (الأصل) التي تنتمي لها
        # لعرض اسم المهارة مع الخيار (مثال: "لغات برمجة بايثون") بدلاً من الخيار وحده
        parent_ids = [int(k) for k in saved_answers.keys() if str(k).isdigit()]
        parent_names = {
            s.pk: s.name
            for s in Skill.objects.filter(pk__in=parent_ids).only("pk", "name")
        }
        option_parent_map = {}
        for key, labels in saved_answers.items():
            parent_name = parent_names.get(int(key)) if str(key).isdigit() else None
            for lbl in labels or []:
                option_parent_map.setdefault(lbl, parent_name)

        for sk in skills:
            matched_labels = []
            # تخصصات تطابق حساب العامل فقط
            for s in sk.specializations.all():
                if s.pk in user_spec_ids:
                    matched_labels.append(s.name)

            # مهن تطابق حساب العامل فقط
            for p in sk.professions.all():
                if p.pk in user_prof_ids:
                    matched_labels.append(p.name)

            label = "، ".join(matched_labels) if matched_labels else ""
            chosen_options = saved_answers.get(str(sk.pk), [])

            # اسم العرض: اسم المهارة مع الخيار المختار إن كان الخيار مشتقاً من مهارة من نوع "سؤال"
            display_name = sk.name
            if not chosen_options and sk.display_mode != Skill.DisplayMode.QUESTION and not (sk.code or "").startswith("opt_"):
                parent_name = option_parent_map.get(sk.name)
                if parent_name and not sk.name.startswith(f"{parent_name} — "):
                    display_name = f"{parent_name} — {sk.name}".strip()

            result.append({
                "skill": sk,
                "matching_label": label,
                "chosen_options": chosen_options,
                "display_name": display_name,
            })
        return result


    def all_specializations(self):
        """قائمة التخصصات (الأساسي أولاً) — من علاقات قاعدة البيانات."""
        names = []
        for s in (self.spec_main, self.spec_second):
            if s and getattr(s, "name", None):
                names.append(s.name)
        return names

    def save(self, *args, **kwargs):
        """ضغط صورة البطاقة إلى WebP قبل الحفظ لتقليل الحجم."""
        from .utils import compress_image_to_webp

        for field_name in ("id_image", "profile_picture"):
            f = getattr(self, field_name, None)
            if f and getattr(f, "name", None):
                try:
                    committed = getattr(f, "_committed", True)
                    name = str(f.name).lower()
                    if not committed and not name.endswith(".webp"):
                        raw = f.file
                        raw.name = f.name
                        compressed = compress_image_to_webp(raw)
                        if compressed is not raw:
                            f.save(compressed.name, compressed, save=False)
                except Exception:
                    continue
        super().save(*args, **kwargs)


class ShopProfile(models.Model):
    """بروفايل المحل - يظهر للعمال فقط"""

    user = models.OneToOneField(User, on_delete=models.CASCADE, related_name="shop_profile")
    shop_name = models.CharField(max_length=150, verbose_name="اسم المحل")
    # نوع النشاط من قاعدة البيانات (يدخله الأدمن) — activity_type القديم للتوافق
    activity = models.ForeignKey(
        ShopActivity, on_delete=models.SET_NULL, null=True, blank=True,
        related_name="shops", verbose_name="نوع النشاط التجاري",
    )
    activity_type = models.CharField(max_length=150, blank=True, verbose_name="نوع النشاط التجاري (نص)")
    address = models.CharField(max_length=255, blank=True, verbose_name="العنوان")
    latitude = models.FloatField(null=True, blank=True, verbose_name="خط العرض")
    longitude = models.FloatField(null=True, blank=True, verbose_name="خط الطول")
    description = models.TextField(blank=True, verbose_name="وصف المحل")
    notes = models.TextField(
        blank=True, verbose_name="ملاحظات إضافية",
        help_text="أي تفاصيل إضافية — وإن كان نشاطك غير موجود بالقائمة اذكره هنا.",
    )
    id_image = models.ImageField(upload_to="shop_ids/", blank=True, verbose_name="صورة البطاقة الشخصية")
    shop_image = models.ImageField(upload_to="shop_photos/", blank=True, verbose_name="صورة المحل")
    commercial_reg_no = models.CharField(max_length=50, blank=True, verbose_name="رقم السجل التجاري ")

    def __str__(self):
        return self.shop_name

    def activity_name(self):
        """اسم النشاط: من قاعدة البيانات أولاً ثم النص القديم."""
        if self.activity_id and self.activity:
            return self.activity.name
        return self.activity_type or "نشاط عام"

    def maps_url(self):
        """رابط خرائط جوجل للموقع المحدد."""
        if self.latitude is not None and self.longitude is not None:
            return f"https://www.google.com/maps?q={self.latitude},{self.longitude}"
        return ""

    def get_activity_roles(self):
        """الوظائف الفرعية التابعة لنشاط المحل أو فئته أو المرتبطة بالمحل مباشرة."""
        from django.db.models import Q
        q = Q()
        if self.activity_id:
            q |= (
                Q(activity_id=self.activity_id)
                | Q(activities__id=self.activity_id)
                | Q(activity_links__activity_id=self.activity_id)
            )
            if getattr(self.activity, "category_id", None):
                q |= Q(activity_categories__id=self.activity.category_id)
        q |= Q(shops=self) | Q(shop_links__shop_id=self.pk)
        if not q:
            return ActivityRole.objects.none()
        return ActivityRole.objects.filter(q, is_active=True).distinct().order_by("name")

    def save(self, *args, **kwargs):
        """ضغط صور البطاقة والمحل إلى WebP قبل الحفظ."""
        from .utils import compress_image_to_webp

        for field_name in ("id_image", "shop_image"):
            f = getattr(self, field_name, None)
            if f and getattr(f, "name", None):
                try:
                    committed = getattr(f, "_committed", True)
                    name = str(f.name).lower()
                    if not committed and not name.endswith(".webp"):
                        raw = f.file
                        raw.name = f.name
                        compressed = compress_image_to_webp(raw)
                        if compressed is not raw:
                            f.save(compressed.name, compressed, save=False)
                except Exception:
                    continue
        super().save(*args, **kwargs)


class InstitutionProfile(models.Model):
    """بروفايل المؤسسة التعليمية (مدرسة، جامعة، معهد، أكاديمية، مركز تدريب، إلخ)"""

    user = models.OneToOneField(User, on_delete=models.CASCADE, related_name="institution_profile")
    institution_name = models.CharField(max_length=150, verbose_name="اسم المؤسسة التعليمية")
    institution_type = models.ForeignKey(
        InstitutionType, on_delete=models.SET_NULL, null=True, blank=True,
        related_name="institutions", verbose_name="نوع الجهة التعليمية",
    )
    institution_phone = models.CharField(max_length=20, blank=True, verbose_name="رقم الهاتف")
    manager_name = models.CharField(max_length=150, blank=True, verbose_name="اسم المسؤول")
    address = models.CharField(max_length=255, blank=True, verbose_name="العنوان التفصيلي")
    latitude = models.FloatField(null=True, blank=True, verbose_name="خط العرض")
    longitude = models.FloatField(null=True, blank=True, verbose_name="خط الطول")
    description = models.TextField(blank=True, verbose_name="نبذة / وصف المؤسسة")
    notes = models.TextField(
        blank=True, verbose_name="ملاحظات إضافية",
        help_text="أي تفاصيل إضافية — وإن كان نوع جهتك غير موجود بالقائمة اذكره هنا.",
    )
    commercial_reg_no = models.CharField(max_length=50, blank=True, verbose_name="رقم الترخيص ")
    id_image = models.ImageField(upload_to="institution_ids/", blank=True, verbose_name="صورة البطاقة الشخصية")
    institution_image = models.ImageField(upload_to="institution_photos/", blank=True, verbose_name="صورة للمؤسسة")

    class Meta:
        verbose_name = "بروفايل مؤسسة تعليمية"
        verbose_name_plural = "المؤسسات التعليمية"

    def __str__(self):
        return self.institution_name

    def type_name(self):
        """اسم نوع المؤسسة من قاعدة البيانات."""
        if self.institution_type_id and self.institution_type:
            return str(self.institution_type)
        return "مؤسسة تعليمية"

    def maps_url(self):
        """رابط خرائط جوجل للموقع المحدد."""
        if self.latitude is not None and self.longitude is not None:
            return f"https://www.google.com/maps?q={self.latitude},{self.longitude}"
        return ""

    def get_activity_roles(self):
        """الوظائف الفرعية التابعة لنوع المؤسسة التعليمية أو المرتبطة بالمؤسسة مباشرة."""
        from django.db.models import Q
        q = Q()
        if self.institution_type_id:
            q |= (
                Q(institution_type_id=self.institution_type_id)
                | Q(institution_types__id=self.institution_type_id)
                | Q(institution_type_links__institution_type_id=self.institution_type_id)
            )
        q |= Q(institutions=self) | Q(institution_links__institution_id=self.pk)
        if not q:
            return ActivityRole.objects.none()
        return ActivityRole.objects.filter(q, is_active=True).distinct().order_by("name")

    def save(self, *args, **kwargs):
        """ضغط صورة البطاقة وصورة المؤسسة إلى WebP قبل الحفظ لأقل حجم."""
        from .utils import compress_image_to_webp

        for field_name in ("id_image", "institution_image"):
            f = getattr(self, field_name, None)
            if f and getattr(f, "name", None):
                try:
                    committed = getattr(f, "_committed", True)
                    name = str(f.name).lower()
                    if not committed and not name.endswith(".webp"):
                        raw = f.file
                        raw.name = f.name
                        compressed = compress_image_to_webp(raw)
                        if compressed is not raw:
                            f.save(compressed.name, compressed, save=False)
                except Exception:
                    continue
        super().save(*args, **kwargs)


class ActivityRoleActivityLink(models.Model):
    """ربط الوظيفة الفرعية بنشاط تجاري بالـ ID مع إمكانية تخصيص الاسم لهذا النشاط فقط."""

    role = models.ForeignKey(
        ActivityRole, on_delete=models.CASCADE, related_name="activity_links", verbose_name="الوظيفة الفرعية"
    )
    activity = models.ForeignKey(
        ShopActivity, on_delete=models.CASCADE, related_name="role_links", verbose_name="النشاط التجاري"
    )
    custom_name = models.CharField(
        max_length=150,
        blank=True,
        default="",
        verbose_name="الاسم المخصص لهذا النشاط",
        help_text="اتركه فارغاً ليظهر الاسم الافتراضي للوظيفة، أو اكتب اسماً مخصصاً لهذا النشاط فقط.",
    )
    created_at = models.DateTimeField(auto_now_add=True)

    class Meta:
        unique_together = ("role", "activity")
        ordering = ["activity__name", "role__name"]
        verbose_name = "ربط وظيفة بنشاط"
        verbose_name_plural = "روابط الوظائف بالأنشطة"

    def __str__(self):
        label = self.custom_name or (self.role.name if self.role_id else "—")
        act = self.activity.name if self.activity_id else "—"
        return f"{label} ← {act}"

    def save(self, *args, **kwargs):
        super().save(*args, **kwargs)
        if self.role_id and self.activity_id:
            self.role.activities.add(self.activity_id)

    def delete(self, *args, **kwargs):
        role = self.role
        act_id = self.activity_id
        super().delete(*args, **kwargs)
        if role and act_id:
            role.activities.remove(act_id)
            if role.activity_id == act_id:
                ActivityRole.objects.filter(pk=role.pk).update(activity=None)


class ActivityRoleShopLink(models.Model):
    """ربط الوظيفة الفرعية بمحل معين بالـ ID مع إمكانية تخصيص الاسم لهذا المحل فقط."""

    role = models.ForeignKey(
        ActivityRole, on_delete=models.CASCADE, related_name="shop_links", verbose_name="الوظيفة الفرعية"
    )
    shop = models.ForeignKey(
        ShopProfile, on_delete=models.CASCADE, related_name="role_links", verbose_name="المحل"
    )
    custom_name = models.CharField(
        max_length=150,
        blank=True,
        default="",
        verbose_name="الاسم المخصص لهذا المحل",
        help_text="اتركه فارغاً ليظهر الاسم الافتراضي، أو اكتب اسماً خاصاً يظهر لهذا المحل فقط.",
    )
    created_at = models.DateTimeField(auto_now_add=True)

    class Meta:
        unique_together = ("role", "shop")
        ordering = ["shop__shop_name", "role__name"]
        verbose_name = "ربط وظيفة بمحل"
        verbose_name_plural = "روابط الوظائف بالمحلات"

    def __str__(self):
        label = self.custom_name or (self.role.name if self.role_id else "—")
        shop_name = self.shop.shop_name if self.shop_id else "—"
        return f"{label} ← {shop_name}"

    def save(self, *args, **kwargs):
        super().save(*args, **kwargs)
        if self.role_id and self.shop_id:
            self.role.shops.add(self.shop_id)

    def delete(self, *args, **kwargs):
        role = self.role
        shop_id = self.shop_id
        super().delete(*args, **kwargs)
        if role and shop_id:
            role.shops.remove(shop_id)


class ActivityRoleInstitutionTypeLink(models.Model):
    """ربط الوظيفة الفرعية بنوع مؤسسة تعليمية بالـ ID مع إمكانية تخصيص الاسم."""

    role = models.ForeignKey(
        ActivityRole, on_delete=models.CASCADE, related_name="institution_type_links", verbose_name="الوظيفة الفرعية"
    )
    institution_type = models.ForeignKey(
        InstitutionType, on_delete=models.CASCADE, related_name="role_links", verbose_name="نوع المؤسسة"
    )
    custom_name = models.CharField(
        max_length=150,
        blank=True,
        default="",
        verbose_name="الاسم المخصص لنوع المؤسسة",
        help_text="اتركه فارغاً ليظهر الاسم الافتراضي، أو اكتب اسماً مخصصاً لهذا النوع من المؤسسات.",
    )
    created_at = models.DateTimeField(auto_now_add=True)

    class Meta:
        unique_together = ("role", "institution_type")
        ordering = ["institution_type__name", "role__name"]
        verbose_name = "ربط وظيفة بنوع مؤسسة"
        verbose_name_plural = "روابط الوظائف بأنواع المؤسسات"

    def __str__(self):
        label = self.custom_name or (self.role.name if self.role_id else "—")
        it_name = self.institution_type.name if self.institution_type_id else "—"
        return f"{label} ← {it_name}"

    def save(self, *args, **kwargs):
        super().save(*args, **kwargs)
        if self.role_id and self.institution_type_id:
            self.role.institution_types.add(self.institution_type_id)

    def delete(self, *args, **kwargs):
        role = self.role
        it_id = self.institution_type_id
        super().delete(*args, **kwargs)
        if role and it_id:
            role.institution_types.remove(it_id)
            if role.institution_type_id == it_id:
                ActivityRole.objects.filter(pk=role.pk).update(institution_type=None)


class ActivityRoleInstitutionLink(models.Model):
    """ربط الوظيفة الفرعية بمؤسسة تعليمية معينة بالـ ID مع إمكانية تخصيص الاسم لهذه المؤسسة فقط."""

    role = models.ForeignKey(
        ActivityRole, on_delete=models.CASCADE, related_name="institution_links", verbose_name="الوظيفة الفرعية"
    )
    institution = models.ForeignKey(
        InstitutionProfile, on_delete=models.CASCADE, related_name="role_links", verbose_name="المؤسسة التعليمية"
    )
    custom_name = models.CharField(
        max_length=150,
        blank=True,
        default="",
        verbose_name="الاسم المخصص لهذه المؤسسة",
        help_text="اتركه فارغاً ليظهر الاسم الافتراضي، أو اكتب اسماً خاصاً يظهر لهذه المؤسسة فقط.",
    )
    created_at = models.DateTimeField(auto_now_add=True)

    class Meta:
        unique_together = ("role", "institution")
        ordering = ["institution__institution_name", "role__name"]
        verbose_name = "ربط وظيفة بمؤسسة"
        verbose_name_plural = "روابط الوظائف بالمؤسسات"

    def __str__(self):
        label = self.custom_name or (self.role.name if self.role_id else "—")
        inst_name = self.institution.institution_name if self.institution_id else "—"
        return f"{label} ← {inst_name}"

    def save(self, *args, **kwargs):
        super().save(*args, **kwargs)
        if self.role_id and self.institution_id:
            self.role.institutions.add(self.institution_id)

    def delete(self, *args, **kwargs):
        role = self.role
        inst_id = self.institution_id
        super().delete(*args, **kwargs)
        if role and inst_id:
            role.institutions.remove(inst_id)


def _sync_role_m2m_links(sender, instance, action, reverse, model, pk_set, **kwargs):
    """مزامنة تلقائية بين حقول ManyToMany في ActivityRole وجداول الروابط ذات الأسماء المخصصة."""
    if action not in {"post_add", "post_remove", "post_clear"}:
        return
    if reverse:
        return

    mapping = {
        ShopActivity: (ActivityRoleActivityLink, "activity_id"),
        ShopProfile: (ActivityRoleShopLink, "shop_id"),
        InstitutionType: (ActivityRoleInstitutionTypeLink, "institution_type_id"),
        InstitutionProfile: (ActivityRoleInstitutionLink, "institution_id"),
    }
    entry = mapping.get(model)
    if entry is None:
        return
    link_cls, fk_field = entry

    if action == "post_add" and pk_set:
        existing = set(
            link_cls.objects.filter(role_id=instance.pk, **{f"{fk_field}__in": pk_set}).values_list(fk_field, flat=True)
        )
        to_create = [
            link_cls(role_id=instance.pk, **{fk_field: target_id})
            for target_id in pk_set
            if target_id not in existing
        ]
        if to_create:
            link_cls.objects.bulk_create(to_create, ignore_conflicts=True)
    elif action == "post_remove" and pk_set:
        link_cls.objects.filter(role_id=instance.pk, **{f"{fk_field}__in": pk_set}).delete()
    elif action == "post_clear":
        link_cls.objects.filter(role_id=instance.pk).delete()


from django.db.models.signals import m2m_changed as _m2m_changed
_m2m_changed.connect(_sync_role_m2m_links, sender=ActivityRole.activities.through)
_m2m_changed.connect(_sync_role_m2m_links, sender=ActivityRole.shops.through)
_m2m_changed.connect(_sync_role_m2m_links, sender=ActivityRole.institution_types.through)
_m2m_changed.connect(_sync_role_m2m_links, sender=ActivityRole.institutions.through)


class ActivityRoleRequest(models.Model):
    """
    طلبات أصحاب المحلات والمؤسسات التعليمية لإضافة وظيفة فرعية جديدة للنشاط أو نوع المؤسسة.
    يراجعها الأدمن ويعتمدها (فيتم إنشاء ActivityRole تلقائياً) أو يرفضها.
    """

    class Status(models.TextChoices):
        PENDING = "pending", "قيد المراجعة"
        APPROVED = "approved", "معتمد"
        REJECTED = "rejected", "مرفوض"

    user = models.ForeignKey(
        User, on_delete=models.CASCADE, related_name="role_requests",
        verbose_name="مقدم الطلب",
    )
    shop = models.ForeignKey(
        "ShopProfile", on_delete=models.CASCADE, null=True, blank=True,
        related_name="role_requests", verbose_name="المحل",
    )
    institution = models.ForeignKey(
        "InstitutionProfile", on_delete=models.CASCADE, null=True, blank=True,
        related_name="role_requests", verbose_name="المؤسسة التعليمية",
    )
    activity = models.ForeignKey(
        ShopActivity, on_delete=models.SET_NULL, null=True, blank=True,
        related_name="role_requests", verbose_name="النشاط التجاري",
    )
    institution_type = models.ForeignKey(
        InstitutionType, on_delete=models.SET_NULL, null=True, blank=True,
        related_name="role_requests", verbose_name="نوع المؤسسة التعليمية",
    )
    name = models.CharField(max_length=150, verbose_name="اسم الوظيفة الفرعية المقترحة")
    description = models.TextField(blank=True, default="", verbose_name="وصف الوظيفة (اختياري)")
    status = models.CharField(
        max_length=20, choices=Status.choices, default=Status.PENDING,
        db_index=True, verbose_name="حالة الطلب",
    )
    admin_notes = models.TextField(blank=True, default="", verbose_name="ملاحظات الإدارة")
    created_role = models.ForeignKey(
        ActivityRole, on_delete=models.SET_NULL, null=True, blank=True,
        related_name="origin_request", verbose_name="الوظيفة المنشأة",
    )
    created_at = models.DateTimeField(auto_now_add=True, verbose_name="تاريخ الطلب")
    updated_at = models.DateTimeField(auto_now=True, verbose_name="تاريخ التحديث")

    class Meta:
        ordering = ["-created_at"]
        verbose_name = "طلب إضافة وظيفة فرعية"
        verbose_name_plural = "طلبات إضافة الوظائف الفرعية"

    def __str__(self):
        target = self.activity.name if self.activity else (self.institution_type.name if self.institution_type else "عام")
        return f"{self.name} ({target}) - {self.get_status_display()}"

    def target_name(self):
        if self.activity:
            return f"نشاط: {self.activity.name}"
        if self.institution_type:
            return f"نوع مؤسسة: {self.institution_type.name}"
        return "عام"


class DirectoryUnlock(models.Model):
    """سجل فتح صاحب عمل (محل/مؤسسة) لملف كادر في دليل المهنيين والأكاديميين.

    يضمن أن كل ملف يُفتح مرة واحدة فقط ويُحسب مرة واحدة في رصيد الباقة أو التجربة.
    """

    employer = models.ForeignKey(
        User, on_delete=models.CASCADE,
        related_name="directory_unlocks", verbose_name="صاحب العمل",
    )
    worker = models.ForeignKey(
        User, on_delete=models.CASCADE,
        related_name="profile_unlocked_by", verbose_name="الكادر المفتوح ملفه",
    )
    created_at = models.DateTimeField(auto_now_add=True, verbose_name="تاريخ الفتح")

    class Meta:
        ordering = ["-created_at"]
        verbose_name = "فتح ملف "
        verbose_name_plural = "ملفات  مفتوحة"
        constraints = [
            models.UniqueConstraint(fields=["employer", "worker"], name="unique_directory_unlock"),
        ]

    def __str__(self):
        return f"{self.employer.display_name} ← {self.worker.display_name}"


class JobOpenRecord(models.Model):
    """سجل الوظائف التي فتحها المستخدم (لضبط حد إكمال البيانات)."""

    user = models.ForeignKey(
        User,
        on_delete=models.CASCADE,
        related_name="job_open_records",
        verbose_name="المستخدم",
    )
    job = models.ForeignKey(
        "jobs.Job",
        on_delete=models.CASCADE,
        related_name="opened_by_records",
        verbose_name="الوظيفة",
    )
    created_at = models.DateTimeField(auto_now_add=True, verbose_name="تاريخ الفتح")

    class Meta:
        ordering = ["-created_at"]
        verbose_name = "سجل فتح وظيفة"
        verbose_name_plural = "سجلات فتح الوظائف"
        constraints = [
            models.UniqueConstraint(fields=["user", "job"], name="unique_job_open_record"),
        ]


class ProfileOpenRecord(models.Model):
    """سجل ملفات الأشخاص التي فتحها المستخدم (لضبط حد إكمال البيانات)."""

    viewer = models.ForeignKey(
        User,
        on_delete=models.CASCADE,
        related_name="profile_open_records",
        verbose_name="المتصفح",
    )
    target = models.ForeignKey(
        User,
        on_delete=models.CASCADE,
        related_name="viewed_profile_records",
        verbose_name="صاحب الملف",
    )
    created_at = models.DateTimeField(auto_now_add=True, verbose_name="تاريخ الفتح")

    class Meta:
        ordering = ["-created_at"]
        verbose_name = "سجل فتح ملف شخصي"
        verbose_name_plural = "سجلات فتح الملفات الشخصية"
        constraints = [
            models.UniqueConstraint(fields=["viewer", "target"], name="unique_profile_open_record"),
        ]


class Rating(models.Model):
    """تقييم بين مستخدمين (محل/مؤسسة ↔ مهني/أكاديمي) بعد تفاعل."""
    REASON_CHOICES = [
        ("excellent", "ممتاز"),
        ("good", "جيد"),
        ("average", "متوسط"),
        ("poor", "ضعيف"),
        ("unprofessional", "غير احترافي"),
    ]
    from_user = models.ForeignKey("accounts.User", on_delete=models.CASCADE, related_name="ratings_given")
    to_user = models.ForeignKey("accounts.User", on_delete=models.CASCADE, related_name="ratings_received")
    score = models.PositiveSmallIntegerField(default=5)
    reason = models.CharField(max_length=20, choices=REASON_CHOICES, default="good")
    comment = models.CharField(max_length=300, blank=True)
    created_at = models.DateTimeField(auto_now_add=True)

    class Meta:
        ordering = ["-created_at"]
        unique_together = ("from_user", "to_user")

    def __str__(self):
        return f"{self.from_user} -> {self.to_user}: {self.score}"


class HelpText(models.Model):
    title = models.CharField(max_length=200, verbose_name="العنوان")
    body = models.TextField(verbose_name="النص")
    order = models.PositiveIntegerField(default=0, verbose_name="الترتيب")
    is_active = models.BooleanField(default=True, verbose_name="مفعل")
    created_at = models.DateTimeField(auto_now_add=True)

    class Meta:
        ordering = ["order", "-created_at"]
        verbose_name = "نص مساعدة"
        verbose_name_plural = "نصوص المساعدة"

    def __str__(self):
        return self.title


from django.db.models.signals import m2m_changed
from django.dispatch import receiver


@receiver(m2m_changed, sender=Skill.specializations.through)
@receiver(m2m_changed, sender=Skill.professions.through)
def _on_skill_relations_changed(sender, instance, action, **kwargs):
    """تحديث وقت المهارة عند ربطها أو فك ربطها بتخصص أو مهنة ليتم إشعار الكوادر التابعين لذلك."""
    if action in ("post_add", "post_remove", "post_clear"):
        from django.utils import timezone
        now = timezone.now()
        if isinstance(instance, Skill):
            Skill.objects.filter(pk=instance.pk).update(updated_at=now)
        elif hasattr(instance, "skills"):
            instance.skills.update(updated_at=now)


# ================= نظام الإشعارات والتنبيهات الموجهة =================
class Notification(models.Model):
    """إشعار موجه من إدارة المنصة للمستخدمين أو فئات محددة."""

    class Source(models.TextChoices):
        ADMIN = "admin", "إدارة المنصة"
        JOB = "job", "وظائف ومطابقة"
        APPLICATION = "application", "تقديم وقبول وتوظيف"
        SEEK = "seek", "طلب توظيف مباشر"

    class TargetGroup(models.TextChoices):
        ALL = "all", "جميع المستخدمين"
        PROFESSIONAL = "professional", "المهنيين والحرفيين فقط"
        ACADEMIC = "academic", "الأكاديميين والمتعلمين فقط"
        SHOP_OWNER = "shop_owner", "أصحاب المحلات فقط"
        INSTITUTION = "institution", "المؤسسات التعليمية فقط"
        SPECIFIC = "specific", "مستخدمون محددون"

    class NotificationType(models.TextChoices):
        INFO = "info", "معلومات عامة"
        SUCCESS = "success", "نجاح / تهنئة"
        WARNING = "warning", "تنبيه هام"
        URGENT = "urgent", "إشعار عاجل"

    source = models.CharField(
        max_length=20,
        choices=Source.choices,
        default=Source.ADMIN,
        db_index=True,
        verbose_name="مصدر الإشعار",
    )
    is_system = models.BooleanField(
        default=True,
        db_index=True,
        verbose_name="إشعار إدارة / نظام",
    )
    title = models.CharField(max_length=200, verbose_name="عنوان الإشعار")
    message = models.TextField(verbose_name="نص الإشعار")
    notification_type = models.CharField(
        max_length=20,
        choices=NotificationType.choices,
        default=NotificationType.INFO,
        verbose_name="نوع الإشعار",
    )
    target_group = models.CharField(
        max_length=20,
        choices=TargetGroup.choices,
        default=TargetGroup.ALL,
        verbose_name="الفئة المستهدفة",
    )
    specific_users = models.ManyToManyField(
        "accounts.User",
        blank=True,
        related_name="specific_notifications",
        verbose_name="مستخدمون محددون (عند اختيار مستخدمون محددون)",
    )
    link = models.CharField(
        max_length=255,
        blank=True,
        default="",
        verbose_name="رابط توجيه اختياري",
        help_text="مثال: /jobs/ أو رابط صفحة باقات الاشتراك",
    )
    created_by = models.ForeignKey(
        "accounts.User",
        on_delete=models.SET_NULL,
        null=True,
        blank=True,
        related_name="sent_notifications",
        verbose_name="المرسل من الإدارة",
    )
    created_at = models.DateTimeField(auto_now_add=True, verbose_name="تاريخ الإرسال")

    class Meta:
        ordering = ["-created_at"]
        verbose_name = "إشعار مستخدمين"
        verbose_name_plural = "إشعارات المستخدمين (إرسال وتنبيهات)"

    def __str__(self):
        return f"{self.title} [{self.get_target_group_display()}]"

    def distribute(self):
        """توزيع الإشعار على المستخدمين المستهدفين."""
        users_qs = User.objects.filter(is_active=True)

        if self.target_group == self.TargetGroup.ALL:
            targets = users_qs
        elif self.target_group == self.TargetGroup.PROFESSIONAL:
            targets = users_qs.filter(
                role=User.Roles.WORKER,
                worker_profile__worker_type=WorkerProfile.WorkerType.PROFESSIONAL,
            )
        elif self.target_group == self.TargetGroup.ACADEMIC:
            targets = users_qs.filter(
                role=User.Roles.WORKER,
                worker_profile__worker_type=WorkerProfile.WorkerType.ACADEMIC,
            )
        elif self.target_group == self.TargetGroup.SHOP_OWNER:
            targets = users_qs.filter(role=User.Roles.SHOP_OWNER)
        elif self.target_group == self.TargetGroup.INSTITUTION:
            targets = users_qs.filter(role=User.Roles.INSTITUTION)
        elif self.target_group == self.TargetGroup.SPECIFIC:
            targets = self.specific_users.filter(is_active=True)
        else:
            targets = users_qs.none()

        existing_user_ids = set(self.recipients.values_list("user_id", flat=True))
        recipients = [
            NotificationRecipient(notification=self, user=u)
            for u in targets
            if u.pk not in existing_user_ids
        ]
        if recipients:
            NotificationRecipient.objects.bulk_create(recipients, ignore_conflicts=True)
            # إيصال إشعارات الإدارة للشاشة حتى مع إغلاق المتصفح (Web Push).
            try:
                from accounts.services.push_sender import send_web_push

                for recipient in recipients:
                    try:
                        send_web_push(
                            recipient.user,
                            title=self.title,
                            body=self.message,
                            url=self.link or "/accounts/notifications/",
                        )
                    except Exception:
                        continue
            except Exception:
                pass


class NotificationRecipient(models.Model):
    """سجل استلام الإشعار وقراءته وحذفه لكل مستخدم."""

    notification = models.ForeignKey(
        Notification,
        on_delete=models.CASCADE,
        related_name="recipients",
        verbose_name="الإشعار",
    )
    user = models.ForeignKey(
        "accounts.User",
        on_delete=models.CASCADE,
        related_name="user_notifications",
        verbose_name="المستخدم المستلم",
    )
    is_read = models.BooleanField(default=False, db_index=True, verbose_name="تمت القراءة")
    read_at = models.DateTimeField(null=True, blank=True, verbose_name="تاريخ القراءة")
    is_deleted = models.BooleanField(default=False, db_index=True, verbose_name="تم الحذف من حساب المستخدم")
    deleted_at = models.DateTimeField(null=True, blank=True, verbose_name="تاريخ الحذف")
    created_at = models.DateTimeField(auto_now_add=True, verbose_name="تاريخ الاستلام")

    class Meta:
        ordering = ["-created_at"]
        verbose_name = "مستلم الإشعار"
        verbose_name_plural = "سجلات استلام الإشعارات"
        constraints = [
            models.UniqueConstraint(fields=["notification", "user"], name="unique_notification_recipient"),
        ]

    def __str__(self):
        status = "مقروء" if self.is_read else "جديد"
        return f"{self.user.display_name} - {self.notification.title} ({status})"

    def mark_as_read(self):
        if not self.is_read:
            self.is_read = True
            self.read_at = timezone.now()
            self.save(update_fields=["is_read", "read_at"])

    def soft_delete(self):
        if not self.is_deleted:
            self.is_deleted = True
            self.deleted_at = timezone.now()
            self.save(update_fields=["is_deleted", "deleted_at"])


class WebPushDevice(models.Model):
    """بيانات اشتراك المتصفح في إشعارات الويب الفورية (Push Notifications)."""

    user = models.ForeignKey(
        "accounts.User",
        on_delete=models.CASCADE,
        related_name="push_devices",
        verbose_name="المستخدم",
    )
    endpoint = models.TextField(unique=True, verbose_name="رابط الاشتراك (Endpoint)")
    p256dh = models.CharField(max_length=255, blank=True, default="", verbose_name="مفتاح p256dh")
    auth = models.CharField(max_length=255, blank=True, default="", verbose_name="رمز auth")
    user_agent = models.CharField(max_length=255, blank=True, default="", verbose_name="معلومات المتصفح")
    is_active = models.BooleanField(default=True, verbose_name="نشط")
    created_at = models.DateTimeField(auto_now_add=True, verbose_name="تاريخ التسجيل")
    updated_at = models.DateTimeField(auto_now=True, verbose_name="آخر تحديث")

    class Meta:
        ordering = ["-updated_at"]
        verbose_name = "جهاز إشعارات ويب"
        verbose_name_plural = "أجهزة إشعارات الويب (Push Devices)"

    def __str__(self):
        return f"PushDevice: {self.user.display_name} ({self.created_at.strftime('%Y-%m-%d')})"


class DailyOtpCounter(models.Model):
    """عداد إرسال رموز OTP اليومي لكل رقم هاتف (مخزن في قاعدة البيانات بدل ذاكرة العملية)."""

    phone = models.CharField(max_length=32, db_index=True, verbose_name="رقم الهاتف")
    date = models.DateField(db_index=True, verbose_name="التاريخ")
    count = models.PositiveIntegerField(default=0, verbose_name="عدد الإرسالات")
    updated_at = models.DateTimeField(auto_now=True, verbose_name="آخر تحديث")

    class Meta:
        constraints = [
            models.UniqueConstraint(fields=["phone", "date"], name="uniq_daily_otp_phone_date"),
        ]
        verbose_name = "عداد OTP اليومي"
        verbose_name_plural = "عدادات OTP اليومية"

    def __str__(self):
        return f"{self.phone} ({self.date}): {self.count}"


class AccountDeletionAudit(models.Model):
    """سجل تدقيق مجهول لحذف الحسابات (بدون أي بيانات شخصية أو رموز تحقق)."""

    user_id_hash = models.CharField(max_length=64, db_index=True, verbose_name="بصمة معرّف المستخدم")
    deleted_at = models.DateTimeField(auto_now_add=True, db_index=True, verbose_name="تاريخ الحذف")
    channel = models.CharField(max_length=20, blank=True, default="", verbose_name="قناة التحقق")
    reason = models.CharField(max_length=255, blank=True, default="", verbose_name="سبب الحذف")

    class Meta:
        ordering = ["-deleted_at"]
        verbose_name = "سجل حذف حساب"
        verbose_name_plural = "سجلات حذف الحسابات"

    def __str__(self):
        return f"{self.user_id_hash[:12]} ({self.channel}) @ {self.deleted_at:%Y-%m-%d}"


