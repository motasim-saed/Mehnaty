from django import forms
from django.db.models import Q

from accounts.models import ActivityRole, PlatformSettings

from .models import Application, Job


class JobForm(forms.ModelForm):
    """نشر وظيفة — ثلاثة سياقات:

    - صاحب المحل: وظائف نشاط محله + الدوام إلزامي + سكن/تغذية (الفورم السابق كما هو).
    - المؤسسة (زر الموظفين): وظائف التوظيف فقط (غير تدريسية) — فورم العمال:
      الدوام اختياري وبلا سكن/تغذية وبلا حصص.
    - المؤسسة (زر المعلمين): وظائف التدريس فقط — فورم المعلمين:
      عدد الحصص بالأسبوع ومدة الحصة، والدوام اختياري وبلا سكن/تغذية.
    """

    KIND_STAFF = "staff"
    KIND_TEACHER = "teacher"
    KIND_CHOICES = (KIND_STAFF, KIND_TEACHER)

    activity_role = forms.ModelChoiceField(
        queryset=ActivityRole.objects.none(),
        label="الوظيفة الشاغرة المطلوبة *",
        empty_label="— اختر الوظيفة —",
        help_text="تصل وظيفتك تلقائياً لمن سجل نفس المهنة أو التخصص — مهنيين وأكاديميين.",
    )
    sessions_per_week = forms.IntegerField(
        label="عدد الحصص المطلوبة بالأسبوع *",
        min_value=1, max_value=60, required=False,
        help_text="مثال: 12 حصة أسبوعياً.",
    )
    lecture_duration_minutes = forms.IntegerField(
        label="مدة الحصة / المحاضرة (بالدقيقة) *",
        min_value=15, max_value=300, required=False,
        help_text="مثال: 45 دقيقة للحصة المدرسية.",
    )
    shift_one_from = forms.TimeField(
        label="من *", widget=forms.TimeInput(attrs={"type": "time"}), required=True,
    )
    shift_one_to = forms.TimeField(
        label="إلى *", widget=forms.TimeInput(attrs={"type": "time"}), required=True,
    )
    shift_two_from = forms.TimeField(
        label="من *", widget=forms.TimeInput(attrs={"type": "time"}), required=False,
    )
    shift_two_to = forms.TimeField(
        label="إلى *", widget=forms.TimeInput(attrs={"type": "time"}), required=False,
    )

    class Meta:
        model = Job
        fields = [
            "title",
            "activity_role",
            "sessions_per_week",
            "lecture_duration_minutes",
            "shift_one_from",
            "shift_one_to",
            "is_two_shifts",
            "shift_two_from",
            "shift_two_to",
            "housing",
            "meals",
            "salary_offer",
            "description",
            "notes",
        ]
        labels = {
            "title": "اسم الوظيفة *",
            "activity_role": "الوظيفة الشاغرة المطلوبة *",
            "is_two_shifts": "دوام فترتين (باستراحة بينهما)",
            "housing": "يشمل سكن",
            "meals": "يشمل تغذية",
            "salary_offer": "الأجر اليومي",
            "description": "وصف العمل المطلوب",
            "notes": "ملاحظات إضافية",
        }
        help_texts = {
            "salary_offer": "اتركه فارغاً إذا كان الأجر بالاتفاق بعد المقابلة.",
            "notes": "أي تفاصيل إضافية للمتقدمين.",
        }
        widgets = {
            "notes": forms.Textarea(attrs={"rows": 2, "placeholder": "ملاحظات إضافية للمتقدمين..."}),
        }

    def __init__(self, *args, user=None, kind=None, **kwargs):
        super().__init__(*args, **kwargs)
        self.shop_activity = None
        self.owner_shop = None
        self.owner_institution = None
        self.owner_institution_type = None
        self.teaching_map = {}
        # الحد الأقصى للمتقدمين تحدده الإدارة/الباقة فقط — لا يظهر في فورم صاحب العمل
        if not self.instance.pk:
            try:
                if user is not None and getattr(user, "is_authenticated", False):
                    self.instance.max_applicants = user.get_max_job_applicants()
                else:
                    self.instance.max_applicants = PlatformSettings.get_settings().default_max_job_applicants
            except Exception:
                self.instance.max_applicants = 5
        # الزر المختار في شاشة المؤسسة: موظفين (افتراضي) أو معلمين
        self.kind = kind if kind in self.KIND_CHOICES else self.KIND_STAFF
        if user is not None and getattr(user, "is_authenticated", False):
            try:
                shop = user.shop_profile
            except Exception:
                shop = None
            self.owner_shop = shop
            if shop is not None and getattr(shop, "activity_id", None):
                self.shop_activity = shop.activity
            else:
                try:
                    institution = user.institution_profile
                except Exception:
                    institution = None
                self.owner_institution = institution
                if institution is not None and getattr(institution, "institution_type_id", None):
                    self.owner_institution_type = institution.institution_type
        if self.shop_activity is not None:
            roles = self.owner_shop.roles.filter(is_active=True).distinct().select_related(
                "activity"
            )
            if not roles.exists():
                roles = ActivityRole.objects.filter(is_active=True).filter(
                    Q(activity=self.shop_activity) | Q(activities=self.shop_activity)
                ).distinct().select_related("activity")
            self.fields["activity_role"].help_text = (
                f"وظائف نشاطك ({self.shop_activity.name}) فقط — تصل لمن سجل نفس المهنة أو التخصص."
            )
        elif self.owner_institution_type is not None:
            owner_q = (
                Q(institution_type=self.owner_institution_type)
                | Q(institution_types=self.owner_institution_type)
            )
            owner_institution_roles = None
            if self.owner_institution is not None:
                owner_institution_roles = self.owner_institution.roles.filter(is_active=True)
            if self.is_teacher_kind:
                roles = (owner_institution_roles or ActivityRole.objects.none()).filter(
                    is_teaching=True
                ).distinct().select_related("institution_type")
                if not roles.exists():
                    roles = ActivityRole.objects.filter(
                        is_active=True,
                        is_teaching=True,
                    ).filter(owner_q).distinct().select_related("institution_type")
                self.fields["activity_role"].label = "المهمة التدريسية المطلوبة *"
                self.fields["activity_role"].help_text = (
                    f"وظائف التدريس لنوع مؤسستك ({self.owner_institution_type.name}) —"
                    " حدد عدد الحصص ومدة الحصة."
                )
            else:
                roles = (owner_institution_roles or ActivityRole.objects.none()).filter(
                    is_teaching=False
                ).distinct().select_related("institution_type")
                if not roles.exists():
                    roles = ActivityRole.objects.filter(
                        is_active=True,
                        is_teaching=False,
                    ).filter(owner_q).distinct().select_related("institution_type")
                self.fields["activity_role"].label = "الموظف المطلوب *"
                self.fields["activity_role"].help_text = (
                    f"وظائف التوظيف لنوع مؤسستك ({self.owner_institution_type.name}) —"
                    " فورم الموظفين العادي بلا حصص."
                )
                # فورم الموظفين: بلا حقول تدريس
                del self.fields["sessions_per_week"]
                del self.fields["lecture_duration_minutes"]
            # المؤسسات: الدوام اختياري وبلا سكن/تغذية
            self.fields["shift_one_from"].required = False
            self.fields["shift_one_to"].required = False
            self.fields["shift_one_from"].label = "من (اختياري)"
            self.fields["shift_one_to"].label = "إلى (اختياري)"
            del self.fields["housing"]
            del self.fields["meals"]
        else:
            roles = ActivityRole.objects.filter(is_active=True).select_related(
                "activity", "institution_type"
            )
        self.fields["activity_role"].queryset = roles
        self.teaching_map = {r.pk: bool(r.is_teaching) for r in roles}
        # تحديد صريح عند النشر: كل وظيفة موسومة [تعليم ] أو [توظيف ]
        # التعليم = يدرّس (تفتح فورم الحصص) — التوظيف = عمل عادي (الفورم السابق)
        def _role_label(role):
            tag = "[تعليم]" if role.is_teaching else " [توظيف]"
            return f"{tag} {role.name}"
        self.fields["activity_role"].label_from_instance = _role_label

    @property
    def is_teacher_kind(self):
        return self.kind == self.KIND_TEACHER

    @property
    def is_institution_form(self):
        return self.owner_institution_type is not None

    def clean(self):
        cleaned = super().clean()
        role = cleaned.get("activity_role")
        if role:
            # الوظيفة يجب أن تنتمي لجهة صاحب العمل (نشاط محله أو نوع مؤسسته)
            shop_role_allowed = bool(
                self.owner_shop is not None
                and self.owner_shop.roles.filter(pk=role.pk).exists()
            )
            if self.shop_activity is not None and not shop_role_allowed and not (
                role.activity_id == self.shop_activity.id
                or role.activities.filter(pk=self.shop_activity.id).exists()
            ):
                self.add_error(
                    "activity_role",
                    f"الوظيفة الفرعية يجب أن تنتمي لنشاط محلك ({self.shop_activity.name}) فقط.",
                )
            elif self.owner_institution_type is not None and not (
                self.owner_institution is not None
                and self.owner_institution.roles.filter(pk=role.pk).exists()
            ) and not (
                role.institution_type_id == self.owner_institution_type.id
                or role.institution_types.filter(pk=self.owner_institution_type.id).exists()
            ):
                self.add_error(
                    "activity_role",
                    f"الوظيفة يجب أن تنتمي لنوع مؤسستك ({self.owner_institution_type.name}) فقط.",
                )
            # الزر يجب أن يطابق نوع الوظيفة: معلمين = تدريس، موظفين = توظيف
            if self.is_institution_form:
                if self.is_teacher_kind and not getattr(role, "is_teaching", False):
                    self.add_error("activity_role", "زر المعلمين مخصص لوظائف التدريس فقط.")
                elif not self.is_teacher_kind and getattr(role, "is_teaching", False):
                    self.add_error("activity_role", "زر الموظفين مخصص لوظائف التوظيف (غير التدريس).")
            # فورم التدريس: الحصص والمدة لازمان — وغير التدريس: تُمسحان
            if getattr(role, "is_teaching", False):
                if not cleaned.get("sessions_per_week"):
                    self.add_error("sessions_per_week", "حدد عدد الحصص المطلوبة بالأسبوع.")
                if not cleaned.get("lecture_duration_minutes"):
                    self.add_error(
                        "lecture_duration_minutes", "حدد مدة الحصة / المحاضرة بالدقيقة."
                    )
            else:
                cleaned["sessions_per_week"] = None
                cleaned["lecture_duration_minutes"] = None
                self.instance.sessions_per_week = None
                self.instance.lecture_duration_minutes = None
        # الفترة الثانية لازمة فقط عند تفعيل دوام الفترتين
        if cleaned.get("is_two_shifts"):
            if not cleaned.get("shift_two_from") or not cleaned.get("shift_two_to"):
                self.add_error(
                    "shift_two_from",
                    "حدد بداية ونهاية الفترة الثانية — أو ألغِ خيار الفترتين.",
                )
        return cleaned


class ApplicationForm(forms.ModelForm):
    class Meta:
        model = Application
        fields = ["message"]
        labels = {"message": "رسالة التقديم"}
        widgets = {"message": forms.Textarea(attrs={"rows": 3})}
