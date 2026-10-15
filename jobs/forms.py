from django import forms

from accounts.models import ActivityRole

from .models import Application, Job


class JobForm(forms.ModelForm):
    """نشر وظيفة: الاسم + الدور الفرعي من نشاط حساب صاحب العمل فقط.

    - نوع النشاط لا يُعرض — يُؤخذ تلقائياً من نشاط المحل المسجل.
    - قائمة الوظائف الفرعية تُفلتر بنشاط صاحب العمل الحالي.
    - المطابقة تتم عبر اسم الدور مقابل مهن العمال وتخصصات الأكاديميين.
    - الدوام فترة واحدة (من-إلى) افتراضياً، أو فترتان باستراحة بينهما.
    """

    activity_role = forms.ModelChoiceField(
        queryset=ActivityRole.objects.none(),
        label="الوظيفة الشاغرة المطلوبة *",
        empty_label="— اختر الوظيفة —",
        help_text="تصل وظيفتك تلقائياً لمن سجل نفس المهنة أو التخصص — مهنيين وأكاديميين.",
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

    def __init__(self, *args, user=None, **kwargs):
        super().__init__(*args, **kwargs)
        activity = None
        if user is not None and getattr(user, "is_authenticated", False):
            try:
                shop = user.shop_profile
            except Exception:
                shop = None
            if shop is not None and getattr(shop, "activity_id", None):
                activity = shop.activity
        if activity is not None:
            self.fields["activity_role"].queryset = ActivityRole.objects.filter(
                is_active=True, activity=activity
            ).select_related("activity")
            self.fields["activity_role"].help_text = (
                f"وظائف نشاطك ({activity.name}) فقط — تصل لمن سجل نفس المهنة أو التخصص."
            )
        else:
            self.fields["activity_role"].queryset = ActivityRole.objects.filter(
                is_active=True
            ).select_related("activity")

    def clean(self):
        cleaned = super().clean()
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
