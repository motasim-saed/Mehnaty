import datetime
import re
from django import forms
from django.contrib.auth.forms import AuthenticationForm
from .models import (
    InstitutionProfile,
    InstitutionType,
    College,
    PlatformDiscoverySource,
    Profession,
    ProfessionCategory,
    ReferralRecord,
    ShopActivity,
    ShopActivityCategory,
    Skill,
    ShopProfile,
    Specialization,
    User,
    WorkerProfile,
)
from .utils import compress_image_to_webp


def _normalize_phone(value):
    """توحيد رقم الهاتف: إزالة المسافات والشرطات مع السماح بـ + في البداية."""
    if not value:
        return value
    v = re.sub(r"[\s\-()]", "", value.strip())
    return v


def _validate_phone(value, label="رقم الهاتف"):
    v = _normalize_phone(value)
    if not re.fullmatch(r"\+?\d{7,15}", v or ""):
        raise forms.ValidationError(f"{label} غير صحيح — أدخل 7 إلى 15 رقماً (مثال: 770123456).")

    return v


class UserLoginForm(forms.Form):
    """تسجيل الدخول الموحد لجميع فئات المستخدمين برقم الجوال وكلمة السر."""

    phone = forms.CharField(
        label="رقم الجوال",
        widget=forms.TextInput(attrs={
            "placeholder": "77XXXXXXXX",
            "inputmode": "tel",
            "dir": "ltr",
            "autofocus": True,
            "autocomplete": "username",
            "class": "form-control",
        }),
    )

    password = forms.CharField(
        label="كلمة السر",
        widget=forms.PasswordInput(attrs={
            "placeholder": "••••••••",
            "autocomplete": "current-password",
            "class": "form-control",
        }),
    )

    def clean(self):
        cleaned_data = super().clean()
        phone = (cleaned_data.get("phone") or "").strip()
        password = cleaned_data.get("password")

        if phone and password:
            digits = re.sub(r"\D", "", phone)
            user = User.objects.select_related("worker_profile", "shop_profile", "institution_profile").filter(username=digits).first() or \
                   User.objects.select_related("worker_profile", "shop_profile", "institution_profile").filter(phone=phone).first() or \
                   User.objects.select_related("worker_profile", "shop_profile", "institution_profile").filter(phone__endswith=digits[-7:] if len(digits) >= 7 else digits).first()

            if not user:
                raise forms.ValidationError("لا يوجد حساب مسجل برقم الجوال هذا. يرجى التأكد من الرقم.")

            if not user.has_usable_password():
                # الحساب لم يعيّن كلمة سر بعد
                self.user_needs_password_set = user

                return cleaned_data
            from django.contrib.auth import authenticate
            authenticated_user = authenticate(username=user.username, password=password)

            if authenticated_user is None:
                raise forms.ValidationError("كلمة السر غير صحيحة. يرجى التأكد وإعادة المحاولة أو استعادة كلمة السر.")

            if not authenticated_user.is_active:
                self.user_needs_verification = authenticated_user

                return cleaned_data
            self.user_cache = authenticated_user

        return cleaned_data


class ForgotPasswordForm(forms.Form):
    """طلب رمز استعادة كلمة السر عبر رقم الجوال."""
    phone = forms.CharField(
        label="رقم الجوال المسجل",
        widget=forms.TextInput(attrs={
            "placeholder": "77XXXXXXXX",
            "inputmode": "tel",
            "dir": "ltr",
            "autofocus": True,
            "autocomplete": "tel",
            "class": "form-control",
        }),
        help_text="أدخل رقم الجوال المرتبط بحسابك وسنرسل لك رمز التحقق.",
    )

    def clean_phone(self):
        phone = self.cleaned_data.get("phone", "")
        v = _validate_phone(phone, "رقم الجوال")

        return v


class SetNewPasswordForm(forms.Form):
    """تعيين أو إعادة تعيين كلمة السر مع التأكيد."""
    password1 = forms.CharField(
        label="كلمة السر الجديدة",
        min_length=6,
        widget=forms.PasswordInput(attrs={
            "placeholder": "6 أحرف أو أرقام على الأقل",
            "autocomplete": "new-password",
            "class": "form-control",
            "autofocus": True,
        }),
        help_text="اختر كلمة سر قوية (6 خانات على الأقل).",
    )
    password2 = forms.CharField(
        label="تأكيد كلمة السر",
        min_length=6,
        widget=forms.PasswordInput(attrs={
            "placeholder": "أعد كتابة كلمة السر للتأكيد",
            "autocomplete": "new-password",
            "class": "form-control",
        }),
    )

    def clean(self):
        cleaned_data = super().clean()
        p1 = cleaned_data.get("password1")
        p2 = cleaned_data.get("password2")
        if p1 and p2 and p1 != p2:
            self.add_error("password2", "كلمتا السر غير متطابقتين. يرجى التأكد.")
        return cleaned_data


class ChangeUserPasswordForm(forms.Form):
    """تغيير كلمة المرور من داخل الملف الشخصي للمستخدم المسجل."""

    old_password = forms.CharField(
        label="كلمة المرور الحالية",
        required=False,
        widget=forms.PasswordInput(attrs={
            "placeholder": "أدخل كلمة المرور الحالية",
            "autocomplete": "current-password",
            "class": "form-control",
        }),
    )
    new_password1 = forms.CharField(
        label="كلمة المرور الجديدة",
        min_length=6,
        widget=forms.PasswordInput(attrs={
            "placeholder": "6 أحرف أو أرقام على الأقل",
            "autocomplete": "new-password",
            "class": "form-control",
        }),
        help_text="اختر كلمة مرور قوية وسهلة التذكر (6 خانات على الأقل).",
    )
    new_password2 = forms.CharField(
        label="تأكيد كلمة المرور الجديدة",
        min_length=6,
        widget=forms.PasswordInput(attrs={
            "placeholder": "أعد كتابة كلمة المرور الجديدة للتأكيد",
            "autocomplete": "new-password",
            "class": "form-control",
        }),
    )

    def __init__(self, user, *args, **kwargs):
        self.user = user
        super().__init__(*args, **kwargs)
        if not user.has_usable_password():
            self.fields.pop("old_password", None)
        else:
            self.fields["old_password"].required = True

    def clean_old_password(self):
        old_pwd = self.cleaned_data.get("old_password")
        if self.user.has_usable_password():
            if not self.user.check_password(old_pwd):
                raise forms.ValidationError("كلمة المرور الحالية غير صحيحة. يرجى التأكد وإعادة المحاولة.")
        return old_pwd

    def clean(self):
        cleaned_data = super().clean()
        p1 = cleaned_data.get("new_password1")
        p2 = cleaned_data.get("new_password2")
        if p1 and p2 and p1 != p2:
            self.add_error("new_password2", "كلمتا المرور غير متطابقتين. يرجى التأكد.")
        return cleaned_data
# للتوافقية
WorkerLoginForm = UserLoginForm


class BaseWorkerRegisterForm(forms.ModelForm):
    """الحقول المشتركة بين المهني والأكاديمي."""

    how_heard = forms.ChoiceField(
        choices=(),
        label="كيف تعرفت على المنصة؟ *",
        widget=forms.RadioSelect,
        required=False,
    )

    referrer_phone = forms.CharField(
        max_length=20,
        required=False,
        label="رقم هاتف الناشر ",
        widget=forms.TextInput(attrs={"placeholder": "77XXXXXXXX", "inputmode": "tel", "dir": "ltr"}),
        help_text="إذا سجلت بدعوة من شخص، أدخل رقمه واسمه .",
    )

    referrer_name = forms.CharField(
        max_length=150,
        required=False,
        label="اسم الشخص الذي ارشدك  ",
        widget=forms.TextInput(attrs={"placeholder": "اسم الشخص "}),
    )

    gender = forms.ChoiceField(
        choices=WorkerProfile.Gender.choices,
        label="الجنس *",
        widget=forms.RadioSelect,
        help_text="اختر نوع جنسك .",
    )
    worker_type = forms.ChoiceField(
        choices=WorkerProfile.WorkerType.choices,
        label="نوع التقديم *",
        widget=forms.RadioSelect,
    )
    full_name = forms.CharField(
        max_length=150,
        label="الاسم الكامل *",
        widget=forms.TextInput(attrs={"placeholder": "مثال:   معتصم سعيد محمد ", "autocomplete": "name"}),
    )

    phone = forms.CharField(
        max_length=20,
        label="رقم الهاتف *",
        widget=forms.TextInput(attrs={"placeholder": "77XXXXXXXX", "inputmode": "tel", "dir": "ltr", "autocomplete": "tel"}),
        help_text="رقم فريد — ستسجل الدخول به.",
    )

    whatsapp = forms.CharField(
        max_length=20,
        required=False,
        label="رقم الواتساب (اختياري)",
        widget=forms.TextInput(attrs={"placeholder": "نفس رقم الهاتف أو رقم آخر", "inputmode": "tel", "dir": "ltr"}),
        help_text="اتركه فارغاً إذا كان نفس رقم الهاتف.",
    )

    age = forms.IntegerField(
        min_value=15, max_value=100, required=False, label="العمر",
        widget=forms.NumberInput(attrs={"min": 15, "max": 100, "inputmode": "numeric", "placeholder": "مثال: 25"}),
    )

    city = forms.CharField(
        max_length=100, label="المحافظة *",
        widget=forms.TextInput(attrs={"placeholder": "مثال: إب"}),
    )

    district = forms.CharField(
        max_length=100, required=False, label="المديرية",
        widget=forms.TextInput(attrs={"placeholder": "مثال: جبلة "}),
    )

    national_id = forms.CharField(
        max_length=20, label="رقم البطاقة الشخصية *",
        widget=forms.TextInput(attrs={"placeholder": "رقم البطاقة الوطنية", "inputmode": "numeric", "dir": "ltr"}),
        help_text="يُستخدم للتوثيق وزيادة الثقة — لا يظهر علناً.",
    )

    profile_picture = forms.ImageField(
        required=False,
        label="الصورة الشخصية",
        help_text="صورة شخصية  — يزيد من موثوقية ملفك وفرص قبولك.",
    )

    id_image = forms.ImageField(
        label="صورة البطاقة الشخصية *",
        help_text="صورة واضحة  للبطاقة الشخصية",
    )

    bio = forms.CharField(
        widget=forms.Textarea(attrs={"rows": 3, "placeholder": "عرّف بنفسك..."}),
        required=False, label="نبذة تعريفية",
    )

    notes = forms.CharField(
        widget=forms.Textarea(attrs={"rows": 2, "placeholder": "مثال: مهنتي حداد  — لم أجدها في القائمة"}),
        required=False, label="ملاحظات إضافية",
        help_text="إن لم تجد مهنتك في القائمة: اختر «مهنة أخرى» واكتب اسم مهنتك هنا.",
    )

    def __init__(self, *args, **kwargs):
        super().__init__(*args, **kwargs)
        try:
            sources = PlatformDiscoverySource.objects.filter(is_active=True).order_by("order", "id")
            if sources.exists():
                self.fields["how_heard"].choices = [
                    (str(s.pk), f"{s.icon} {s.name}".strip() if s.icon else s.name) for s in sources
                ]
            else:
                self.fields["how_heard"].choices = WorkerProfile.HeardSource.choices
        except Exception:
            self.fields["how_heard"].choices = WorkerProfile.HeardSource.choices

    class Meta:
        model = User
        fields = ("full_name", "phone", "whatsapp", "city")

    def clean_phone(self):
        v = _validate_phone(self.cleaned_data.get("phone"), "رقم الهاتف")

        if User.objects.filter(phone=v).exists():
            raise forms.ValidationError("هذا الرقم مسجل مسبقاً — سجّل الدخول به بدل إنشاء حساب جديد.")

        return v

    def clean_whatsapp(self):
        w = self.cleaned_data.get("whatsapp")

        if not w:
            return w

        return _validate_phone(w, "رقم الواتساب")

    def clean_national_id(self):
        v = re.sub(r"[\s\-]", "", (self.cleaned_data.get("national_id") or ""))

        if not re.fullmatch(r"\d{6,20}", v):
            raise forms.ValidationError("رقم البطاقة غير صحيح — أدخل أرقاماً فقط (6 إلى 20 رقماً).")

        if WorkerProfile.objects.filter(national_id=v).exists():
            raise forms.ValidationError("رقم البطاقة هذا مسجل مسبقاً.")

        return v

    def _clean_image(self, field_name, max_mb=5, required=True):
        f = self.cleaned_data.get(field_name)

        if not f:
            if required:
                raise forms.ValidationError("هذا الحقل مطلوب.")

            return None

        if f.size and f.size > max_mb * 1024 * 1024:
            raise forms.ValidationError(f"حجم الصورة كبير — الحد الأقصى {max_mb}MB.")
        ctype = getattr(f, "content_type", "")

        if ctype and not ctype.startswith("image/"):
            raise forms.ValidationError("الملف يجب أن يكون صورة (JPG/PNG/WEBP).")

        return compress_image_to_webp(f)

    def clean_id_image(self):
        return self._clean_image("id_image", max_mb=5, required=True)

    def clean_profile_picture(self):
        return self._clean_image("profile_picture", max_mb=5, required=False)

    def clean(self):
        cleaned = super().clean()

        if cleaned.get("phone") and not cleaned.get("whatsapp"):
            cleaned["whatsapp"] = cleaned["phone"]

        ref_phone = cleaned.get("referrer_phone")
        phone = cleaned.get("phone")
        if ref_phone and phone:
            ref_digits = re.sub(r"\D", "", ref_phone)
            phone_digits = re.sub(r"\D", "", phone)
            if ref_digits and ref_digits == phone_digits:
                self.add_error("referrer_phone", "لا يمكنك إدخال رقم هاتفك الشخصي كناشر.")

        return cleaned


class ProfessionalWorkerRegisterForm(BaseWorkerRegisterForm):
    """فورم العامل المهني: فئة المهنة + المهن (من قاعدة البيانات) + سنوات الخبرة فقط."""

    profession_category = forms.ModelChoiceField(
        queryset=ProfessionCategory.objects.filter(is_active=True),
        label="فئة المهنة *",
        empty_label="اختر فئة المهنة",
        widget=forms.Select(attrs={"class": "form-select-sm"}),
        required=True,
        error_messages={"required": "يرجى اختيار فئة المهنة أولاً."},
    )

    professions = forms.MultipleChoiceField(
        choices=[],
        label="اختر المهن التي تجيدها  *",
        widget=forms.CheckboxSelectMultiple, required=True,
    )

    experience_years = forms.IntegerField(
        min_value=0, max_value=60, initial=0, label="سنوات الخبرة *",
        widget=forms.NumberInput(attrs={"min": 0, "max": 60, "inputmode": "numeric", "placeholder": "مثال: 5"}),
    )

    cv_file = forms.FileField(
        required=False,
        label="السيرة الذاتية (CV) (اختياري)",
        help_text="PDF أو Word بحد أقصى 10MB.",
    )

    def clean_cv_file(self):
        f = self.cleaned_data.get("cv_file")
        if not f:
            return f
        if f.size and f.size > 10 * 1024 * 1024:
            raise forms.ValidationError("حجم السيرة الذاتية كبير — الحد الأقصى 10MB.")
        name = (getattr(f, "name", "") or "").lower()
        ctype = (getattr(f, "content_type", "") or "").lower()
        if not name.endswith((".pdf", ".doc", ".docx")) and ctype not in (
            "application/pdf",
            "application/msword",
            "application/vnd.openxmlformats-officedocument.wordprocessingml.document",
        ):
            raise forms.ValidationError("السيرة الذاتية يجب أن تكون PDF أو Word.")
        return f

    def __init__(self, *args, **kwargs):
        super().__init__(*args, **kwargs)
        # المهن تُجلب من قاعدة البيانات (يدخلها الأدمن)
        self.fields["professions"].choices = [
            (str(p.pk), str(p)) for p in Profession.objects.filter(is_active=True)
        ]

    def clean(self):
        cleaned = super().clean()
        cleaned["worker_type"] = WorkerProfile.WorkerType.PROFESSIONAL
        # معالجة ترتيب المهن: الأولى = الرئيسية

        if hasattr(self.data, "getlist"):
            selected = self.data.getlist("professions")
        else:
            v = self.data.get("professions", [])
            selected = v if isinstance(v, list) else ([v] if v else [])
        selected = selected or cleaned.get("professions") or []

        if not selected:
            self.add_error("professions", "يرجى اختيار مهنة واحدة على الأقل.")
        else:
            if len(selected) > 3:
                self.add_error("professions", "يمكنك اختيار 3 مهن كحد أقصى.")
            else:
                objs = list(Profession.objects.filter(pk__in=selected, is_active=True))
                by_id = {str(o.pk): o for o in objs}
                ordered = [by_id[s] for s in selected if s in by_id]

                if len(ordered) != len(selected):
                    self.add_error("professions", "إحدى المهن المختارة غير صالحة.")
                else:
                    cleaned["profession_objs"] = ordered

        return cleaned


class AcademicWorkerRegisterForm(BaseWorkerRegisterForm):
    """فورم الباحث الأكاديمي."""

    degree = forms.ChoiceField(
        choices=[("", "اختر المؤهل الأكاديمي")] + list(WorkerProfile.DEGREE_CHOICES),
        label="المؤهل الأكاديمي *",
        widget=forms.Select,
        error_messages={"required": "يرجى اختيار المؤهل الأكاديمي."},
    )

    college = forms.ModelChoiceField(
        queryset=College.objects.filter(is_active=True), label="الكلية *",
        empty_label="اختر الكلية",
        widget=forms.Select(attrs={"class": "form-select-sm"}),
    )

    specializations = forms.MultipleChoiceField(
        choices=[],
        label="اختر تخصصك *",
        widget=forms.CheckboxSelectMultiple, required=True,
    )

    university = forms.CharField(
        max_length=150, label="الجامعة التي تدرس أو تخرجت منها *",
        widget=forms.TextInput(attrs={"placeholder": "مثال: جامعة إب"}),
    )

    is_studying = forms.BooleanField(
        required=False,
        label="مازلت أدرس (لم أتخرج بعد)",
        widget=forms.CheckboxInput,
    )

    graduation_year = forms.IntegerField(
        label="سنة التخرج",
        required=False,
        widget=forms.NumberInput(attrs={"placeholder": "مثال: 2022", "inputmode": "numeric", "dir": "ltr"}),
        help_text="بين 1960 وسنة اليوم — تُترك فارغة إذا كنت مازلت تدرس.",
    )

    cv_file = forms.FileField(required=False, label="السيرة الذاتية (CV) (اختياري)", help_text="PDF أو Word بحد أقصى 10MB.")

    def __init__(self, *args, **kwargs):
        super().__init__(*args, **kwargs)
        # التخصصات تُجلب من قاعدة البيانات (تدخلها الإدارة)
        self.fields["specializations"].choices = [
            (str(s.pk), str(s)) for s in Specialization.objects.filter(is_active=True)
        ]
        # نص حقل الملاحظات مناسب للتخصص لا المهنة
        self.fields["notes"].help_text = "إن لم تجد تخصصك في القائمة: اختر «تخصص آخر» واكتب اسم تخصصك هنا."
        self.fields["notes"].widget.attrs["placeholder"] = "مثال: تخصصي امن سيبراني  — لم أجده في القائمة"

    def clean_cv_file(self):
        f = self.cleaned_data.get("cv_file")

        if not f:
            return f

        if f.size and f.size > 10 * 1024 * 1024:
            raise forms.ValidationError("حجم السيرة الذاتية كبير — الحد الأقصى 10MB.")
        name = (getattr(f, "name", "") or "").lower()
        ctype = (getattr(f, "content_type", "") or "").lower()

        if not name.endswith((".pdf", ".doc", ".docx")) and ctype not in ("application/pdf", "application/msword","application/vnd.openxmlformats-officedocument.wordprocessingml.document",):
            raise forms.ValidationError("السيرة الذاتية يجب أن تكون PDF أو Word.")

        return f

    def clean_degree(self):
        degree = self.cleaned_data.get("degree")

        if not degree:
            raise forms.ValidationError("يرجى اختيار المؤهل الأكاديمي.")

        return degree

    def clean_graduation_year(self):
        y = self.cleaned_data.get("graduation_year")

        # إذا كان مازال يدرس فلا حاجة لسنة التخرج
        if self.data.get("is_studying"):
            return None

        current = datetime.date.today().year

        if y is None:
            raise forms.ValidationError("سنة التخرج مطلوبة — أو حدد خيار «مازلت أدرس».")

        if y < 1960 or y > current:
            raise forms.ValidationError(f"سنة التخرج يجب أن تكون بين 1960 و {current}.")

        return y

    def clean_university(self):
        v = (self.cleaned_data.get("university") or "").strip()

        if len(v) < 2:
            raise forms.ValidationError("يرجى إدخال اسم الجامعة.")

        return v

    def clean(self):
        cleaned = super().clean()
        cleaned["worker_type"] = WorkerProfile.WorkerType.ACADEMIC
        # معالجة التخصصات: واحد أو اثنان كحد أقصى — الأول هو الأساسي

        if hasattr(self.data, "getlist"):
            selected = self.data.getlist("specializations")
        else:
            v = self.data.get("specializations", [])
            selected = v if isinstance(v, list) else ([v] if v else [])
        selected = selected or cleaned.get("specializations") or []

        if not selected:
            self.add_error("specializations", "يرجى اختيار تخصص واحد على الأقل.")
        else:
            if len(selected) > 2:
                self.add_error("specializations", "يمكنك اختيار تخصصين كحد أقصى.")
            else:
                objs = list(Specialization.objects.filter(pk__in=selected, is_active=True))
                by_id = {str(o.pk): o for o in objs}
                ordered = [by_id[s] for s in selected if s in by_id]

                if len(ordered) != len(selected):
                    self.add_error("specializations", "أحد التخصصات المختارة غير صالح.")
                else:
                    college = cleaned.get("college")
                    if college and any(s.college_id and s.college_id != college.pk for s in ordered):
                        self.add_error("specializations", "التخصصات المختارة لا تنتمي إلى الكلية المحددة.")
                    else:
                        cleaned["spec_objs"] = ordered

        return cleaned
# اسم عام للتوافق + مصنع اختيار الفورم حسب النوع

WorkerRegisterForm = AcademicWorkerRegisterForm

WORKER_FORMS = {
    WorkerProfile.WorkerType.PROFESSIONAL: ProfessionalWorkerRegisterForm,
    WorkerProfile.WorkerType.ACADEMIC: AcademicWorkerRegisterForm,
}


def get_worker_form(worker_type):
    """إرجاع كلاس الفورم المناسب لنوع المتقدم."""

    return WORKER_FORMS.get(worker_type, AcademicWorkerRegisterForm)


class ShopRegisterForm(forms.Form):
    """فورم تسجيل صاحب المحل — يدعم تحديد الموقع بالـ GPS، لصق رابط الخرائط، أو العنوان المكتوب."""

    how_heard = forms.ChoiceField(
        choices=(),
        required=False,
        label="كيف تعرفت على المنصة؟",
        widget=forms.RadioSelect,
    )

    referrer_phone = forms.CharField(
        max_length=20,
        required=False,
        label="رقم هاتف الناشر ",
        widget=forms.TextInput(attrs={"placeholder": "77XXXXXXXX", "inputmode": "tel", "dir": "ltr"}),
        help_text="إذا سجلت بدعوة من شخص، أدخل رقمه واسمه .",
    )

    referrer_name = forms.CharField(
        max_length=150,
        required=False,
        label="اسم الشخص الذي ارشدك ",
        widget=forms.TextInput(attrs={"placeholder": "اسم الشخص  "}),
    )

    full_name = forms.CharField(
        max_length=150, label="الاسم *",
        widget=forms.TextInput(attrs={"placeholder": "مثال:   معـتصم سعيــد ", "autocomplete": "name"}),
    )

    phone = forms.CharField(
        max_length=20, label="رقم الهاتف *",
        widget=forms.TextInput(attrs={"placeholder": "77XXXXXXXX", "inputmode": "tel", "dir": "ltr", "autocomplete": "tel"}),
        help_text="رقم فريد — سيصلك عليه رمز التحقق.",
    )

    whatsapp = forms.CharField(
        max_length=20, required=False, label="رقم الواتساب (اختياري)",
        widget=forms.TextInput(attrs={"placeholder": "اتركه فارغاً إذا كان نفس رقم الهاتف", "inputmode": "tel", "dir": "ltr"}),
    )

    shop_name = forms.CharField(
        max_length=150, label="اسم المحل *",
        widget=forms.TextInput(attrs={"placeholder": "مثال: ورشة النور للصيانة"}),
    )

    activity_category = forms.ModelChoiceField(
        queryset=ShopActivityCategory.objects.filter(is_active=True),
        label="فئة النشاط التجاري *", empty_label="— اختر الفئة —",
        required=True,
    )

    activity = forms.ModelChoiceField(
        queryset=ShopActivity.objects.filter(is_active=True),
        label="نوع النشاط التجاري *", empty_label="— اختر النشاط —",
    )

    city = forms.CharField(
        max_length=100, label="المدينة   *",
        widget=forms.TextInput(attrs={"placeholder": "مثال: إب"}),
    )

    maps_link = forms.CharField(
        max_length=500, required=False, label="رابط خرائط جوجل أو الإحداثيات ",
        widget=forms.TextInput(attrs={
            "placeholder": "الصق رابط Google Maps أو الإحداثيات (مثال: 15.3694, 44.1910)",
            "dir": "ltr",
            "id": "id_maps_link",
        }),
        help_text="يمكنك لصق رابط موقع محلك من تطبيق خرائط جوجل مباشرة.",
    )

    address = forms.CharField(
        max_length=255, required=False, label="العنوان الوصفي المكتوب",
        widget=forms.TextInput(attrs={
            "placeholder": "مثال: شارع حدة - جوار بنك التضامن",
            "id": "id_address",
        }),
        help_text="اكتب العنوان بالتفصيل لمساعدة المتقدمين على الوصول إليك.",
    )

    latitude = forms.FloatField(widget=forms.HiddenInput(), required=False)

    longitude = forms.FloatField(widget=forms.HiddenInput(), required=False)

    id_image = forms.ImageField(
        label="صورة البطاقة الشخصية *",
        help_text="صورة واضحة  للمدير ",
    )

    shop_image = forms.ImageField(
        label="صورة المحل *",
        help_text="صورة واجهة المحل  للمساعده على التوثيق والوصول السريع .",
    )

    description = forms.CharField(
        widget=forms.Textarea(attrs={"rows": 3, "placeholder": "صف نشاط محلك باختصار..."}),
        required=False, label="وصف المحل",
    )

    notes = forms.CharField(
        widget=forms.Textarea(attrs={"rows": 2, "placeholder": " أي تفاصيل إضافية تريدون إخبارنا بها مثلا قم بذكر نوع الوظائف الفرعيه التي تخص نشاطك..."}),
        required=False, label="ملاحظات إضافية",
        help_text="إن كان نشاطك التجاري غير موجود في القائمة اذكره هنا.",
    )

    commercial_reg_no = forms.CharField(
        max_length=50, required=False, label="رقم السجل التجاري ",
        widget=forms.TextInput(attrs={"placeholder": "اختياري", "dir": "ltr"}),
    )

    def __init__(self, *args, **kwargs):
        super().__init__(*args, **kwargs)
        try:
            sources = PlatformDiscoverySource.objects.filter(is_active=True).order_by("order", "id")
            if sources.exists():
                self.fields["how_heard"].choices = [
                    (str(s.pk), f"{s.icon} {s.name}".strip() if s.icon else s.name) for s in sources
                ]
            else:
                self.fields["how_heard"].choices = WorkerProfile.HeardSource.choices
        except Exception:
            self.fields["how_heard"].choices = WorkerProfile.HeardSource.choices

    def clean_phone(self):
        v = _validate_phone(self.cleaned_data.get("phone"), "رقم الهاتف")

        if User.objects.filter(phone=v).exists():
            raise forms.ValidationError("هذا الرقم مسجل مسبقاً — سجّل الدخول برمز التحقق.")

        return v

    def clean_whatsapp(self):
        w = self.cleaned_data.get("whatsapp")

        if not w:
            return w

        return _validate_phone(w, "رقم الواتساب")

    def _clean_image(self, field_name, max_mb=5):
        f = self.cleaned_data.get(field_name)

        if not f:
            raise forms.ValidationError("هذا الحقل مطلوب.")

        if f.size and f.size > max_mb * 1024 * 1024:
            raise forms.ValidationError(f"حجم الصورة كبير — الحد الأقصى {max_mb}MB.")
        ctype = getattr(f, "content_type", "")

        if ctype and not ctype.startswith("image/"):
            raise forms.ValidationError("الملف يجب أن يكون صورة (JPG/PNG).")

        return compress_image_to_webp(f)

    def clean_id_image(self):
        return self._clean_image("id_image")

    def clean_shop_image(self):
        return self._clean_image("shop_image")

    def clean(self):
        cleaned = super().clean()

        if cleaned.get("phone") and not cleaned.get("whatsapp"):
            cleaned["whatsapp"] = cleaned["phone"]

        ref_phone = cleaned.get("referrer_phone")
        phone = cleaned.get("phone")
        if ref_phone and phone:
            ref_digits = re.sub(r"\D", "", ref_phone)
            phone_digits = re.sub(r"\D", "", phone)
            if ref_digits and ref_digits == phone_digits:
                self.add_error("referrer_phone", "لا يمكنك إدخال رقم هاتفك الشخصي كناشر.")
        # استخراج الإحداثيات من رابط الخرائط إن وُجد ولم تُحدد مسبقاً
        maps_link = (cleaned.get("maps_link") or "").strip()
        lat = cleaned.get("latitude")
        lng = cleaned.get("longitude")

        if maps_link and (lat is None or lng is None):
            # البحث عن صيغ الإحداثيات المختلفة داخل الرابط أو النص
            coord_match = re.search(r"(-?\d+\.\d{3,})[,\s/]+(-?\d+\.\d{3,})", maps_link)

            if coord_match:
                try:
                    cleaned["latitude"] = float(coord_match.group(1))
                    cleaned["longitude"] = float(coord_match.group(2))
                    lat = cleaned["latitude"]
                    lng = cleaned["longitude"]

                except (ValueError, IndexError):
                    pass
        has_location = lat is not None and lng is not None
        has_address = bool((cleaned.get("address") or "").strip())
        # التحقق الإلزامي: إما الموقع على الخريطة أو العنوان المكتوب

        if not has_location and not has_address:
            self.add_error(
                "address",
                "يرجى تحديد موقع المحل على الخريطة (بالزر/النقر/لصق الرابط) أو كتابة العنوان الوصفي (يُفضّل تحديد الموقع على الخريطة)."
            )

        return cleaned


class InstitutionRegisterForm(forms.Form):
    """فورم تسجيل صاحب المؤسسة التعليمية (مدرسة، معهد، جامعة، أكاديمية، مركز تدريب...)."""

    how_heard = forms.ChoiceField(
        choices=(),
        required=False,
        label="كيف تعرفت على المنصة؟",
        widget=forms.RadioSelect,
    )

    referrer_phone = forms.CharField(
        max_length=20,
        required=False,
        label="رقم هاتف الناشر ",
        widget=forms.TextInput(attrs={"placeholder": "77XXXXXXXX", "inputmode": "tel", "dir": "ltr"}),
        help_text="إذا سجلت بدعوة من شخص، أدخل رقمه واسمه.",
    )

    referrer_name = forms.CharField(
        max_length=150,
        required=False,
        label="اسم الشخص الذي ارشدك ",
        widget=forms.TextInput(attrs={"placeholder": "اسم الشخص  "}),
    )

    # --- 1) بيانات المدير / المسؤول ---

    full_name = forms.CharField(
        max_length=150, label="اسم المدير *",
        widget=forms.TextInput(attrs={"placeholder": "مثال: د. عبدالكريم أحمد الشامي", "autocomplete": "name"}),
    )

    phone = forms.CharField(
        max_length=20, label="رقم جوال المدير   *",
        widget=forms.TextInput(attrs={"placeholder": "77XXXXXXXX", "inputmode": "tel", "dir": "ltr", "autocomplete": "tel"}),
        help_text="رقم فريد — ستسجل الدخول به وسيصلك عليه رمز التحقق.",
    )

    whatsapp = forms.CharField(
        max_length=20, required=False, label="رقم الواتساب ",
        widget=forms.TextInput(attrs={"placeholder": "اتركه فارغاً إذا كان نفس رقم الجوال", "inputmode": "tel", "dir": "ltr"}),
    )

    # --- 2) بيانات المؤسسة التعليمية ---

    institution_name = forms.CharField(
        max_length=150, label="اسم المؤسسة التعليمية *",
        widget=forms.TextInput(attrs={"placeholder": "مثال: مدارس النخبة الأهلية الحديثة  "}),
    )

    institution_type = forms.ModelChoiceField(
        queryset=InstitutionType.objects.filter(is_active=True),
        label="نوع الجهة التعليمية *",
        empty_label="— اختر نوع الجهة التعليمية —",
    )

    city = forms.CharField(
        max_length=100, label="المحافظة   *",
        widget=forms.TextInput(attrs={"placeholder": "مثال: إب"}),
    )

    description = forms.CharField(
        widget=forms.Textarea(attrs={"rows": 3, "placeholder": "نبذة عن المؤسسة، المراحل التعليمية، البرامج أو الأقسام المتوفرة..."}),
        required=False, label="نبذة / وصف المؤسسة",
    )

    notes = forms.CharField(
        widget=forms.Textarea(attrs={"rows": 2, "placeholder": " أي تفاصيل إضافية تريدون إخبارنا بها مثلا قم بذكر نوع الوظائف الفرعيه التي تخص نشاطك "}),
        required=False, label="ملاحظات إضافية",
        help_text="إن كان نوع جهتكم غير موجود في القائمة اذكروه هنا.",
    )

    commercial_reg_no = forms.CharField(
        max_length=50, required=False, label="رقم السجل التجاري   ",
        widget=forms.TextInput(attrs={"placeholder": " ترخيص وزارة التربية / التعليم العالي  ", "dir": "ltr"}),
    )

    # --- 3) موقع المؤسسة والعنوان ---

    maps_link = forms.CharField(
        max_length=500, required=False, label="رابط خرائط جوجل أو الإحداثيات ",
        widget=forms.TextInput(attrs={
            "placeholder": "الصق رابط Google Maps أو الإحداثيات (مثال: 15.3694, 44.1910)",
            "dir": "ltr",
            "id": "id_maps_link",
        }),
        help_text="يمكنك لصق رابط موقع المؤسسة من تطبيق خرائط جوجل مباشرة.",
    )

    address = forms.CharField(
        max_length=255, required=False, label="العنوان الوصفي المكتوب",
        widget=forms.TextInput(attrs={
            "placeholder": "مثال: شارع الستين الغربي - جوار جولة مذبح",
            "id": "id_address",
        }),
        help_text="اكتب العنوان بالتفصيل لمساعدة  المتقدمين على الوصول إليكم.",
    )

    latitude = forms.FloatField(widget=forms.HiddenInput(), required=False)

    longitude = forms.FloatField(widget=forms.HiddenInput(), required=False)

    # --- 4) الصور والتوثيق (ضغط تلقائي لأقل حجم) ---

    id_image = forms.ImageField(
        label="صورة البطاقة الشخصية للمدير   *",
        help_text="صورة واضحة   للمسئول للتوثيق.",
    )

    institution_image = forms.ImageField(
        label="صورة للمؤسسة \ الشعار *",
        help_text="صورة لواجهة المنشأة أو الشعار .",
    )

    def __init__(self, *args, **kwargs):
        super().__init__(*args, **kwargs)
        try:
            sources = PlatformDiscoverySource.objects.filter(is_active=True).order_by("order", "id")
            if sources.exists():
                self.fields["how_heard"].choices = [
                    (str(s.pk), f"{s.icon} {s.name}".strip() if s.icon else s.name) for s in sources
                ]
            else:
                self.fields["how_heard"].choices = WorkerProfile.HeardSource.choices
        except Exception:
            self.fields["how_heard"].choices = WorkerProfile.HeardSource.choices

    def clean_phone(self):
        v = _validate_phone(self.cleaned_data.get("phone"), "رقم جوال المدير")

        if User.objects.filter(phone=v).exists():
            raise forms.ValidationError("هذا الرقم مسجل مسبقاً — سجّل الدخول برمز التحقق.")

        return v

    def clean_whatsapp(self):
        w = self.cleaned_data.get("whatsapp")

        if not w:
            return w

        return _validate_phone(w, "رقم الواتساب")

    def _clean_image(self, field_name, max_mb=5):
        f = self.cleaned_data.get(field_name)

        if not f:
            raise forms.ValidationError("هذا الحقل مطلوب.")

        if f.size and f.size > max_mb * 1024 * 1024:
            raise forms.ValidationError(f"حجم الصورة كبير — الحد الأقصى {max_mb}MB.")
        ctype = getattr(f, "content_type", "")

        if ctype and not ctype.startswith("image/"):
            raise forms.ValidationError("الملف يجب أن يكون صورة (JPG/PNG/WebP).")

        return compress_image_to_webp(f)

    def clean_id_image(self):
        return self._clean_image("id_image")

    def clean_institution_image(self):
        return self._clean_image("institution_image")

    def clean(self):
        cleaned = super().clean()

        if cleaned.get("phone") and not cleaned.get("whatsapp"):
            cleaned["whatsapp"] = cleaned["phone"]

        ref_phone = cleaned.get("referrer_phone")
        phone = cleaned.get("phone")
        if ref_phone and phone:
            ref_digits = re.sub(r"\D", "", ref_phone)
            phone_digits = re.sub(r"\D", "", phone)
            if ref_digits and ref_digits == phone_digits:
                self.add_error("referrer_phone", "لا يمكنك إدخال رقم هاتفك الشخصي كناشر.")
        # استخراج الإحداثيات من رابط الخرائط إن وُجد ولم تُحدد مسبقاً
        maps_link = (cleaned.get("maps_link") or "").strip()
        lat = cleaned.get("latitude")
        lng = cleaned.get("longitude")

        if maps_link and (lat is None or lng is None):
            coord_match = re.search(r"(-?\d+\.\d{3,})[,\s/]+(-?\d+\.\d{3,})", maps_link)

            if coord_match:
                try:
                    cleaned["latitude"] = float(coord_match.group(1))
                    cleaned["longitude"] = float(coord_match.group(2))
                    lat = cleaned["latitude"]
                    lng = cleaned["longitude"]

                except (ValueError, IndexError):
                    pass
        has_location = lat is not None and lng is not None
        has_address = bool((cleaned.get("address") or "").strip())

        if not has_location and not has_address:
            self.add_error(
                "address",
                "يرجى تحديد موقع المؤسسة على الخريطة أو كتابة العنوان الوصفي."
            )

        return cleaned
# =====================================================================

# نماذج تصحيح البيانات وإعادة التوثيق (للمستخدم عند وجود ملاحظات من الدعم)

# =====================================================================


class WorkerCorrectionForm(forms.Form):
    """فورم تصحيح وتحديث بيانات العامل / الحرفي / الأكاديمي."""

    full_name = forms.CharField(label="الاسم الكامل", max_length=150, required=True)

    city = forms.CharField(label="المدينة  ", max_length=100, required=True)

    district = forms.CharField(label="المديرية  ", max_length=100, required=False)

    gender = forms.ChoiceField(
        label="الجنس", choices=WorkerProfile.Gender.choices,
        widget=forms.RadioSelect, required=False,
    )

    national_id = forms.CharField(label="رقم البطاقة الشخصية", max_length=20, required=False)

    profile_picture = forms.ImageField(
        label="تحديث الصورة الشخصية",
        required=False,
        help_text="ارفع صورة شخصية جديدة واضحة (JPG/PNG/WebP).",
    )

    id_image = forms.ImageField(
        label="تحديث صورة البطاقة الشخصية",
        required=False,
        help_text="ارفع صورة جديدة واضحة في حال طُلب منك تعديلها (JPG/PNG/WebP).",
    )

    bio = forms.CharField(label="نبذة تعريفية", widget=forms.Textarea(attrs={"rows": 3}), required=False)

    notes = forms.CharField(
        label="ملاحظات إضافية",
        widget=forms.Textarea(attrs={"rows": 2, "placeholder": "إن لم تجد مهنتك في القائمة اكتب اسمها هنا..."}),
        required=False,
        help_text="إن لم تجد مهنتك في القائمة اكتب اسم مهنتك هنا.",
    )

    def clean_profile_picture(self):
        f = self.cleaned_data.get("profile_picture")

        if f:
            if f.size and f.size > 5 * 1024 * 1024:
                raise forms.ValidationError("حجم الصورة كبير — الحد الأقصى 5MB.")
            ctype = getattr(f, "content_type", "")

            if ctype and not ctype.startswith("image/"):
                raise forms.ValidationError("الملف يجب أن يكون صورة.")

            return compress_image_to_webp(f)

        return f

    def clean_id_image(self):
        f = self.cleaned_data.get("id_image")

        if f:
            if f.size and f.size > 5 * 1024 * 1024:
                raise forms.ValidationError("حجم الصورة كبير — الحد الأقصى 5MB.")
            ctype = getattr(f, "content_type", "")

            if ctype and not ctype.startswith("image/"):
                raise forms.ValidationError("الملف يجب أن يكون صورة.")

            return compress_image_to_webp(f)

        return f


class ShopCorrectionForm(forms.Form):
    """فورم تصحيح وتحديث بيانات المحل / النشاط التجاري."""

    shop_name = forms.CharField(label="اسم المحل / المنشأة", max_length=150, required=True)

    full_name = forms.CharField(label="اسم المالك / المدير", max_length=150, required=True)

    city = forms.CharField(label="المدينة / المحافظة", max_length=100, required=True)

    address = forms.CharField(label="العنوان التفصيلي", max_length=255, required=False)

    latitude = forms.FloatField(widget=forms.HiddenInput(), required=False)

    longitude = forms.FloatField(widget=forms.HiddenInput(), required=False)

    commercial_reg_no = forms.CharField(label="رقم السجل التجاري", max_length=50, required=False)

    id_image = forms.ImageField(
        label="تحديث صورة البطاقة الشخصية للمالك",
        required=False,
        help_text="ارفع صورة واضحة للبطاقة الشخصية (JPG/PNG/WebP).",
    )

    shop_image = forms.ImageField(
        label="تحديث صورة المحل / الواجهة",
        required=False,
        help_text="ارفع صورة واضحة للمحل أو اللافتة.",
    )

    def _clean_img(self, f):
        if f:
            if f.size and f.size > 5 * 1024 * 1024:
                raise forms.ValidationError("حجم الصورة كبير — الحد الأقصى 5MB.")
            ctype = getattr(f, "content_type", "")
            if ctype and not ctype.startswith("image/"):
                raise forms.ValidationError("الملف يجب أن يكون صورة.")

            return compress_image_to_webp(f)
        return f

    def clean_id_image(self):
        return self._clean_img(self.cleaned_data.get("id_image"))

    def clean_shop_image(self):
        return self._clean_img(self.cleaned_data.get("shop_image"))


class InstitutionCorrectionForm(forms.Form):
    """فورم تصحيح وتحديث بيانات المؤسسة التعليمية."""

    institution_name = forms.CharField(label="اسم المؤسسة التعليمية", max_length=150, required=True)

    manager_name = forms.CharField(label="اسم المدير  ", max_length=150, required=True)

    city = forms.CharField(label="المدينة", max_length=100, required=True)

    address = forms.CharField(label="العنوان التفصيلي", max_length=255, required=False)

    latitude = forms.FloatField(widget=forms.HiddenInput(), required=False)

    longitude = forms.FloatField(widget=forms.HiddenInput(), required=False)

    commercial_reg_no = forms.CharField(label="رقم الترخيص  ", max_length=50, required=False)

    id_image = forms.ImageField(
        label="تحديث صورة البطاقة الشخصية للمدير",
        required=False,
        help_text="ارفع صورة واضحة للبطاقة الشخصية (JPG/PNG/WebP).",
    )

    institution_image = forms.ImageField(
        label="تحديث صورة المؤسسة / الشعار",
        required=False,
        help_text="ارفع صورة لواجهة المؤسسة أو الشعار.",
    )

    def _clean_img(self, f):
        if f:
            if f.size and f.size > 5 * 1024 * 1024:
                raise forms.ValidationError("حجم الصورة كبير — الحد الأقصى 5MB.")
            ctype = getattr(f, "content_type", "")
            if ctype and not ctype.startswith("image/"):
                raise forms.ValidationError("الملف يجب أن يكون صورة.")
            return compress_image_to_webp(f)
        return f

    def clean_id_image(self):
        return self._clean_img(self.cleaned_data.get("id_image"))

    def clean_institution_image(self):
        return self._clean_img(self.cleaned_data.get("institution_image"))


class RatingForm(forms.ModelForm):
    class Meta:
        from .models import Rating
        model = Rating
        fields = ["score", "reason", "comment"]
        widgets = {
            "score": forms.NumberInput(attrs={"min": 1, "max": 5}),
            "comment": forms.TextInput(attrs={"placeholder": "تعليق (اختياري)"}),
        }
