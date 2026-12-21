import datetime
import re
from django import forms
from django.contrib.auth.forms import AuthenticationForm
from .auth_flow import find_user_by_phone
from .models import (
    City,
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


def _city_choices():
    """المدن المتاحة للاختيار من جدول المدن في قاعدة البيانات."""
    return [("", "— اختر المدينة —")] + [
        (c.name, c.name) for c in City.objects.filter(is_active=True)
    ]


def _apply_city_choices(form):
    field = form.fields.get("city")
    if field is None:
        return
    field.choices = _city_choices()
    valid_names = {name for name, _ in field.choices if name}
    initial_city = form.initial.get("city")
    if initial_city and initial_city not in valid_names:
        from .cities import map_city_to_governorate

        mapped = map_city_to_governorate(initial_city)
        if mapped in valid_names:
            form.initial["city"] = mapped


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
            user = find_user_by_phone(phone)
            if not user:
                raise forms.ValidationError("لا يوجد حساب مسجل برقم الجوال هذا. يرجى التأكد من الرقم.")

            self.found_user = user
            if user.has_usable_password():
                from django.contrib.auth import authenticate

                authenticated_user = authenticate(username=user.username, password=password)
                if authenticated_user is not None:
                    if not authenticated_user.is_active:
                        self.user_needs_verification = authenticated_user
                    else:
                        self.user_cache = authenticated_user

        return cleaned_data


class ForgotPasswordForm(forms.Form):
    """طلب رمز استعادة كلمة السر عبر رقم الجوال أو البريد الإلكتروني."""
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
    delivery_method = forms.ChoiceField(
        choices=[("phone", "عبر رقم الجوال (رسالة SMS)"), ("email", "عبر البريد الإلكتروني المسجل")],
        required=False,
        initial="phone",
        label="طريقة استلام رمز التحقق",
        widget=forms.RadioSelect,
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


def _populate_how_heard_choices(field):
    """تعبئة خيارات كيف تعرفت على المنصة من قاعدة البيانات أو القيم الافتراضية."""
    try:
        sources = PlatformDiscoverySource.objects.filter(is_active=True).order_by("order", "id")
        if sources.exists():
            field.choices = [
                (str(s.pk), f"{s.icon} {s.name}".strip() if s.icon else s.name) for s in sources
            ]
        else:
            field.choices = WorkerProfile.HeardSource.choices
    except Exception:
        field.choices = WorkerProfile.HeardSource.choices


def _clean_image_file(f, max_mb=5, required=True):
    """التحقق من صحة الصورة وضغطها إلى WebP."""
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


def _clean_cv_file(f):
    """التحقق من ملف السيرة الذاتية (PDF أو Word بحد أقصى 10MB)."""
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


def _extract_map_coords(cleaned):
    """استخراج إحداثيات الموقع من رابط خرائط جوجل إن لم تكن محددة."""
    maps_link = (cleaned.get("maps_link") or "").strip()
    lat = cleaned.get("latitude")
    lng = cleaned.get("longitude")
    if maps_link and (lat is None or lng is None):
        coord_match = re.search(r"(-?\d+\.\d{3,})[,\s/]+(-?\d+\.\d{3,})", maps_link)
        if coord_match:
            try:
                cleaned["latitude"] = float(coord_match.group(1))
                cleaned["longitude"] = float(coord_match.group(2))
            except (ValueError, IndexError):
                pass
    return cleaned.get("latitude"), cleaned.get("longitude")


def _clean_common_register_fields(form, cleaned):
    """توحيد التحقق من الواتساب المنفصل ورقم الناشر لجميع نماذج التسجيل."""
    phone = cleaned.get("phone")
    if not cleaned.get("has_separate_whatsapp") or not cleaned.get("whatsapp"):
        if phone:
            cleaned["whatsapp"] = phone
    ref_phone = cleaned.get("referrer_phone")
    if ref_phone and phone:
        ref_digits = re.sub(r"\D", "", ref_phone)
        phone_digits = re.sub(r"\D", "", phone)
        if ref_digits and ref_digits == phone_digits:
            form.add_error("referrer_phone", "لا يمكنك إدخال رقم هاتفك الشخصي كناشر.")
    return cleaned


class BaseWorkerRegisterForm(forms.ModelForm):
    """الحقول الأساسية المشتركة عند إنشاء الحساب للكوادر (المهني والأكاديمي)."""

    how_heard = forms.ChoiceField(
        choices=(),
        label="كيف تعرفت على المنصة؟ *",
        widget=forms.RadioSelect,
        required=False,
    )
    full_name = forms.CharField(
        max_length=150,
        label="الاسم الكامل *",
        widget=forms.TextInput(attrs={"placeholder": "مثال: معتصم سعيد محمد", "autocomplete": "name"}),
    )
    gender = forms.ChoiceField(
        choices=WorkerProfile.Gender.choices,
        label="الجنس *",
        widget=forms.RadioSelect,
        help_text="اختر نوع جنسك.",
    )
    worker_type = forms.ChoiceField(
        choices=WorkerProfile.WorkerType.choices,
        label="نوع التقديم *",
        widget=forms.RadioSelect,
    )
    phone = forms.CharField(
        max_length=20,
        label="رقم الهاتف *",
        widget=forms.TextInput(attrs={"placeholder": "77XXXXXXXX", "inputmode": "tel", "dir": "ltr", "autocomplete": "tel"}),
        help_text="رقم فريد — ستسجل الدخول به.",
    )
    has_separate_whatsapp = forms.BooleanField(
        required=False,
        label="رقم الواتساب برقم منفصل",
        help_text="إذا كان رقم الواتساب الخاص بك مختلفاً عن رقم الهاتف حدد هذا الخيار  .",
        widget=forms.CheckboxInput(attrs={"class": "whatsapp-toggle-input"}),
    )
    whatsapp = forms.CharField(
        max_length=20,
        required=False,
        label="رقم الواتساب",
        widget=forms.TextInput(attrs={"placeholder": "أدخل رقم الواتساب المنفصل", "inputmode": "tel", "dir": "ltr"}),
    )
    email = forms.EmailField(
        required=False,
        label="البريد الإلكتروني",
        widget=forms.EmailInput(attrs={"placeholder": "example@email.com", "dir": "ltr", "autocomplete": "email"}),
        help_text="يُستخدم لاستلام رمز التحقق الفوري عند إنشاء الحساب أو استعادة كلمة المرور.",
    )
    age = forms.IntegerField(
        min_value=15,
        max_value=100,
        required=False,
        label="العمر",
        widget=forms.NumberInput(attrs={"min": 15, "max": 100, "inputmode": "numeric", "placeholder": "مثال: 25"}),
    )
    notes = forms.CharField(
        widget=forms.Textarea(attrs={"rows": 2, "placeholder": "إن لم تجد مهنتك أو تخصصك في القائمة اكتبه هنا..."}),
        required=False,
        label="ملاحظات إضافية",
        help_text="إن لم تجد مهنتك في القائمة اكتب اسم مهنتك هنا.",
    )
    referrer_phone = forms.CharField(
        max_length=20,
        required=False,
        label="رقم هاتف الشخص الذي رشحك",
        widget=forms.TextInput(attrs={"placeholder": "77XXXXXXXX", "inputmode": "tel", "dir": "ltr"}),
        help_text="إذا سجلت بدعوة من شخص، أدخل رقمه واسمه.",
    )
    referrer_name = forms.CharField(
        max_length=150,
        required=False,
        label="اسم الشخص الذي رشحك",
        widget=forms.TextInput(attrs={"placeholder": "اسم الشخص"}),
    )

    def __init__(self, *args, **kwargs):
        self.editing_user = kwargs.pop("editing_user", None)
        super().__init__(*args, **kwargs)
        _populate_how_heard_choices(self.fields["how_heard"])

    class Meta:
        model = User
        fields = ("full_name", "phone", "whatsapp", "email")

    def clean_phone(self):
        v = _validate_phone(self.cleaned_data.get("phone"), "رقم الهاتف")
        qs = User.objects.filter(phone=v)
        if self.editing_user is not None:
            qs = qs.exclude(pk=self.editing_user.pk)
        if qs.exists():
            raise forms.ValidationError("هذا الرقم مسجل مسبقاً — سجّل الدخول به بدل إنشاء حساب جديد.")
        return v

    def clean_whatsapp(self):
        w = self.cleaned_data.get("whatsapp")
        if not w:
            return w
        return _validate_phone(w, "رقم الواتساب")

    def clean(self):
        cleaned = super().clean()
        return _clean_common_register_fields(self, cleaned)


class ProfessionalWorkerRegisterForm(BaseWorkerRegisterForm):
    """فورم التسجيل المبسّط للعامل المهني: البيانات الأساسية + فئة المهنة والمهن فقط."""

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
        label="اختر المهن التي تجيدها *",
        widget=forms.CheckboxSelectMultiple,
        required=True,
    )

    def __init__(self, *args, **kwargs):
        super().__init__(*args, **kwargs)
        self.fields["professions"].choices = [
            (str(p.pk), str(p)) for p in Profession.objects.filter(is_active=True)
        ]

    def clean(self):
        cleaned = super().clean()
        cleaned["worker_type"] = WorkerProfile.WorkerType.PROFESSIONAL

        if hasattr(self.data, "getlist"):
            selected = self.data.getlist("professions")
        else:
            v = self.data.get("professions", [])
            selected = v if isinstance(v, list) else ([v] if v else [])
        selected = selected or cleaned.get("professions") or []

        if not selected:
            self.add_error("professions", "يرجى اختيار مهنة واحدة على الأقل.")
        elif len(selected) > 3:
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
    """فورم التسجيل المبسّط للأكاديمي: البيانات الأساسية + المؤهل والكلية والتخصص فقط."""

    degree = forms.ChoiceField(
        choices=[("", "اختر المؤهل الأكاديمي")] + list(WorkerProfile.DEGREE_CHOICES),
        label="المؤهل الأكاديمي *",
        widget=forms.Select,
        error_messages={"required": "يرجى اختيار المؤهل الأكاديمي."},
    )
    college = forms.ModelChoiceField(
        queryset=College.objects.filter(is_active=True),
        label="الكلية *",
        empty_label="اختر الكلية",
        widget=forms.Select(attrs={"class": "form-select-sm"}),
    )
    specializations = forms.MultipleChoiceField(
        choices=[],
        label="اختر تخصصك *",
        widget=forms.CheckboxSelectMultiple,
        required=True,
    )

    def __init__(self, *args, **kwargs):
        super().__init__(*args, **kwargs)
        self.fields["specializations"].choices = [
            (str(s.pk), str(s)) for s in Specialization.objects.filter(is_active=True)
        ]
        self.fields["notes"].help_text = "إن لم تجد تخصصك في القائمة اكتب اسم تخصصك هنا."
        self.fields["notes"].widget.attrs["placeholder"] = "مثال: تخصصي أمن سيبراني — لم أجده في القائمة"

    def clean_degree(self):
        degree = self.cleaned_data.get("degree")
        if not degree:
            raise forms.ValidationError("يرجى اختيار المؤهل الأكاديمي.")
        return degree

    def clean(self):
        cleaned = super().clean()
        cleaned["worker_type"] = WorkerProfile.WorkerType.ACADEMIC

        if hasattr(self.data, "getlist"):
            selected = self.data.getlist("specializations")
        else:
            v = self.data.get("specializations", [])
            selected = v if isinstance(v, list) else ([v] if v else [])
        selected = selected or cleaned.get("specializations") or []

        if not selected:
            self.add_error("specializations", "يرجى اختيار تخصص واحد على الأقل.")
        elif len(selected) > 2:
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


WorkerRegisterForm = AcademicWorkerRegisterForm

WORKER_FORMS = {
    WorkerProfile.WorkerType.PROFESSIONAL: ProfessionalWorkerRegisterForm,
    WorkerProfile.WorkerType.ACADEMIC: AcademicWorkerRegisterForm,
}


def get_worker_form(worker_type):
    """إرجاع كلاس الفورم المناسب لنوع المتقدم."""
    return WORKER_FORMS.get(worker_type, AcademicWorkerRegisterForm)


class ShopRegisterForm(forms.Form):
    """فورم التسجيل المبسّط لصاحب المحل: البيانات الأساسية + اسم المحل وفئة ونوع النشاط فقط."""

    how_heard = forms.ChoiceField(
        choices=(),
        required=False,
        label="كيف تعرفت على المنصة؟",
        widget=forms.RadioSelect,
    )
    full_name = forms.CharField(
        max_length=150,
        label="الاسم *",
        widget=forms.TextInput(attrs={"placeholder": "مثال: معتصم سعيد", "autocomplete": "name"}),
    )
    gender = forms.ChoiceField(
        choices=User.Gender.choices,
        label="الجنس *",
        widget=forms.RadioSelect,
    )
    phone = forms.CharField(
        max_length=20,
        label="رقم الهاتف *",
        widget=forms.TextInput(attrs={"placeholder": "77XXXXXXXX", "inputmode": "tel", "dir": "ltr", "autocomplete": "tel"}),
        help_text="رقم فريد — سيصلك عليه رمز التحقق.",
    )
    has_separate_whatsapp = forms.BooleanField(
        required=False,
        label="رقم الواتساب برقم منفصل",
        help_text="إذا كان رقم الواتساب الخاص بك مختلفاً عن رقم الهاتف حدد هذا الخيار لإدخاله، .",
        widget=forms.CheckboxInput(attrs={"class": "whatsapp-toggle-input"}),
    )
    whatsapp = forms.CharField(
        max_length=20,
        required=False,
        label="رقم الواتساب",
        widget=forms.TextInput(attrs={"placeholder": "أدخل رقم الواتساب المنفصل", "inputmode": "tel", "dir": "ltr"}),
    )
    email = forms.EmailField(
        required=False,
        label="البريد الإلكتروني",
        widget=forms.EmailInput(attrs={"placeholder": "example@email.com", "dir": "ltr", "autocomplete": "email"}),
        help_text="يُستخدم لاستلام رمز التحقق الفوري عند إنشاء الحساب أو استعادة كلمة المرور.",
    )
    age = forms.IntegerField(
        min_value=15,
        max_value=100,
        required=False,
        label="العمر",
        widget=forms.NumberInput(attrs={"min": 15, "max": 100, "inputmode": "numeric", "placeholder": "مثال: 30"}),
    )
    shop_name = forms.CharField(
        max_length=150,
        label="اسم المحل *",
        widget=forms.TextInput(attrs={"placeholder": "مثال: ورشة النور للصيانة"}),
    )
    activity_category = forms.ModelChoiceField(
        queryset=ShopActivityCategory.objects.filter(is_active=True),
        label="فئة النشاط التجاري *",
        empty_label="— اختر الفئة —",
        required=True,
    )
    activity = forms.ModelChoiceField(
        queryset=ShopActivity.objects.filter(is_active=True),
        label="نوع النشاط التجاري *",
        empty_label="— اختر النشاط —",
    )
    city = forms.ChoiceField(
        choices=[],
        label="المدينة *",
        widget=forms.Select,
    )
    maps_link = forms.CharField(
        max_length=500,
        required=False,
        label="رابط خرائط جوجل أو الإحداثيات",
        widget=forms.TextInput(attrs={
            "placeholder": "الصق رابط Google Maps أو الإحداثيات (مثال: 15.3694, 44.1910)",
            "dir": "ltr",
            "id": "id_maps_link",
        }),
    )
    address = forms.CharField(
        max_length=255,
        required=False,
        label="العنوان الوصفي المكتوب",
        widget=forms.TextInput(attrs={"placeholder": "مثال: شارع حدة - جوار بنك التضامن", "id": "id_address"}),
    )
    latitude = forms.FloatField(widget=forms.HiddenInput(), required=False)
    longitude = forms.FloatField(widget=forms.HiddenInput(), required=False)
    notes = forms.CharField(
        widget=forms.Textarea(attrs={"rows": 2, "placeholder": "إن لم تجد نشاطك التجاري في القائمة اكتبه هنا..."}),
        required=False,
        label="ملاحظات إضافية",
        help_text="إن كان نشاطك التجاري غير موجود في القائمة اذكره هنا.",
    )
    referrer_phone = forms.CharField(
        max_length=20,
        required=False,
        label="رقم هاتف الشخص الذي رشحك",
        widget=forms.TextInput(attrs={"placeholder": "77XXXXXXXX", "inputmode": "tel", "dir": "ltr"}),
        help_text="إذا سجلت بدعوة من شخص، أدخل رقمه واسمه.",
    )
    referrer_name = forms.CharField(
        max_length=150,
        required=False,
        label="اسم الشخص الذي رشحك",
        widget=forms.TextInput(attrs={"placeholder": "اسم الشخص"}),
    )

    def __init__(self, *args, **kwargs):
        self.editing_user = kwargs.pop("editing_user", None)
        super().__init__(*args, **kwargs)
        _populate_how_heard_choices(self.fields["how_heard"])
        _apply_city_choices(self)

    def clean_phone(self):
        v = _validate_phone(self.cleaned_data.get("phone"), "رقم الهاتف")
        qs = User.objects.filter(phone=v)
        if self.editing_user is not None:
            qs = qs.exclude(pk=self.editing_user.pk)
        if qs.exists():
            raise forms.ValidationError("هذا الرقم مسجل مسبقاً — سجّل الدخول برمز التحقق.")
        return v

    def clean_whatsapp(self):
        w = self.cleaned_data.get("whatsapp")
        if not w:
            return w
        return _validate_phone(w, "رقم الواتساب")

    def clean(self):
        cleaned = super().clean()
        cleaned = _clean_common_register_fields(self, cleaned)
        lat, lng = _extract_map_coords(cleaned)
        has_location = lat is not None and lng is not None
        has_address = bool((cleaned.get("address") or "").strip())
        if not has_location and not has_address:
            self.add_error(
                "address",
                "يرجى تحديد موقع المحل على الخريطة أو كتابة العنوان الوصفي.",
            )
        return cleaned


class InstitutionRegisterForm(forms.Form):
    """فورم التسجيل المبسّط لصاحب المؤسسة التعليمية: البيانات الأساسية + اسم المؤسسة ونوع الجهة فقط."""

    how_heard = forms.ChoiceField(
        choices=(),
        required=False,
        label="كيف تعرفت على المنصة؟",
        widget=forms.RadioSelect,
    )
    full_name = forms.CharField(
        max_length=150,
        label="اسم المدير / المسؤول *",
        widget=forms.TextInput(attrs={"placeholder": "مثال: د. عبدالكريم أحمد الشامي", "autocomplete": "name"}),
    )
    gender = forms.ChoiceField(
        choices=User.Gender.choices,
        label="الجنس *",
        widget=forms.RadioSelect,
    )
    phone = forms.CharField(
        max_length=20,
        label="رقم جوال المدير *",
        widget=forms.TextInput(attrs={"placeholder": "77XXXXXXXX", "inputmode": "tel", "dir": "ltr", "autocomplete": "tel"}),
        help_text="رقم فريد — ستسجل الدخول به وسيصلك عليه رمز التحقق.",
    )
    has_separate_whatsapp = forms.BooleanField(
        required=False,
        label="رقم الواتساب برقم منفصل",
        help_text="إذا كان رقم الواتساب الخاص بك مختلفاً عن رقم الجوال حدد هذا الخيار لإدخاله، .",
        widget=forms.CheckboxInput(attrs={"class": "whatsapp-toggle-input"}),
    )
    whatsapp = forms.CharField(
        max_length=20,
        required=False,
        label="رقم الواتساب",
        widget=forms.TextInput(attrs={"placeholder": "أدخل رقم الواتساب المنفصل", "inputmode": "tel", "dir": "ltr"}),
    )
    email = forms.EmailField(
        required=False,
        label="البريد الإلكتروني",
        widget=forms.EmailInput(attrs={"placeholder": "example@email.com", "dir": "ltr", "autocomplete": "email"}),
        help_text="يُستخدم لاستلام رمز التحقق الفوري عند إنشاء الحساب أو استعادة كلمة المرور.",
    )
    age = forms.IntegerField(
        min_value=15,
        max_value=100,
        required=False,
        label="العمر",
        widget=forms.NumberInput(attrs={"min": 15, "max": 100, "inputmode": "numeric", "placeholder": "مثال: 35"}),
    )
    institution_name = forms.CharField(
        max_length=150,
        label="اسم المؤسسة التعليمية *",
        widget=forms.TextInput(attrs={"placeholder": "مثال: مدارس النخبة الأهلية الحديثة"}),
    )
    institution_type = forms.ModelChoiceField(
        queryset=InstitutionType.objects.filter(is_active=True),
        label="نوع الجهة التعليمية *",
        empty_label="— اختر نوع الجهة التعليمية —",
    )
    city = forms.ChoiceField(
        choices=[],
        label="المحافظة *",
        widget=forms.Select,
    )
    maps_link = forms.CharField(
        max_length=500,
        required=False,
        label="رابط خرائط جوجل أو الإحداثيات",
        widget=forms.TextInput(attrs={
            "placeholder": "الصق رابط Google Maps أو الإحداثيات (مثال: 15.3694, 44.1910)",
            "dir": "ltr",
            "id": "id_maps_link",
        }),
    )
    address = forms.CharField(
        max_length=255,
        required=False,
        label="العنوان الوصفي المكتوب",
        widget=forms.TextInput(attrs={"placeholder": "مثال: شارع الستين الغربي", "id": "id_address"}),
    )
    latitude = forms.FloatField(widget=forms.HiddenInput(), required=False)
    longitude = forms.FloatField(widget=forms.HiddenInput(), required=False)
    notes = forms.CharField(
        widget=forms.Textarea(attrs={"rows": 2, "placeholder": "إن لم تجد نوع جهتكم في القائمة اذكروه هنا..."}),
        required=False,
        label="ملاحظات إضافية",
        help_text="إن كان نوع جهتكم غير موجود في القائمة اذكروه هنا.",
    )
    referrer_phone = forms.CharField(
        max_length=20,
        required=False,
        label="رقم هاتف الشخص الذي رشحك",
        widget=forms.TextInput(attrs={"placeholder": "77XXXXXXXX", "inputmode": "tel", "dir": "ltr"}),
        help_text="إذا سجلت بدعوة من شخص، أدخل رقمه واسمه.",
    )
    referrer_name = forms.CharField(
        max_length=150,
        required=False,
        label="اسم الشخص الذي رشحك",
        widget=forms.TextInput(attrs={"placeholder": "اسم الشخص"}),
    )

    def __init__(self, *args, **kwargs):
        self.editing_user = kwargs.pop("editing_user", None)
        super().__init__(*args, **kwargs)
        _populate_how_heard_choices(self.fields["how_heard"])
        _apply_city_choices(self)

    def clean_phone(self):
        v = _validate_phone(self.cleaned_data.get("phone"), "رقم جوال المدير")
        qs = User.objects.filter(phone=v)
        if self.editing_user is not None:
            qs = qs.exclude(pk=self.editing_user.pk)
        if qs.exists():
            raise forms.ValidationError("هذا الرقم مسجل مسبقاً — سجّل الدخول برمز التحقق.")
        return v

    def clean_whatsapp(self):
        w = self.cleaned_data.get("whatsapp")
        if not w:
            return w
        return _validate_phone(w, "رقم الواتساب")

    def clean(self):
        cleaned = super().clean()
        cleaned = _clean_common_register_fields(self, cleaned)
        lat, lng = _extract_map_coords(cleaned)
        has_location = lat is not None and lng is not None
        has_address = bool((cleaned.get("address") or "").strip())
        if not has_location and not has_address:
            self.add_error(
                "address",
                "يرجى تحديد موقع المؤسسة على الخريطة أو كتابة العنوان الوصفي.",
            )
        return cleaned


# =====================================================================
# نماذج إكمال البيانات بعد تسجيل الدخول (للملف الشخصي والتوثيق)
# =====================================================================

def _configure_complete_profile_email(form, require_email: bool) -> None:
    """يجعل البريد الإلكتروني مطلوباً في شاشة إكمال البيانات إذا لم يُدخل عند التسجيل."""
    field = form.fields.get("email")
    if not field:
        return
    if require_email:
        field.required = True
        field.label = "البريد الإلكتروني *"
        field.help_text = "مطلوب لإتمام ملفك واستعادة كلمة المرور عند الحاجة."
        field.widget.attrs["required"] = "required"
    else:
        field.required = False
        field.label = "البريد الإلكتروني "


class BaseWorkerCompleteProfileForm(forms.Form):
    """الحقول المؤجلة لإكمال ملف العامل بعد تسجيل الدخول."""

    city = forms.ChoiceField(
        choices=[],
        label="المحافظة *",
        widget=forms.Select,
    )
    district = forms.CharField(
        max_length=100, required=False, label="المديرية",
        widget=forms.TextInput(attrs={"placeholder": "مثال: جبلة"}),
    )
    marital_status = forms.ChoiceField(
        choices=[("", "— اختر الحالة الاجتماعية —")] + list(WorkerProfile.MaritalStatus.choices),
        required=False,
        label="الحالة الاجتماعية",
    )
    current_residence = forms.CharField(
        max_length=150, required=False, label="السكن الحالي",
        widget=forms.TextInput(attrs={"placeholder": "مثال: حي الجحملية / شارع تعز"}),
    )
    experience_years = forms.IntegerField(
        min_value=0, max_value=60, initial=0, label="سنوات الخبرة *",
        widget=forms.NumberInput(attrs={"min": 0, "max": 60, "inputmode": "numeric", "placeholder": "مثال: 5"}),
    )
    cv_file = forms.FileField(
        required=False,
        label="السيرة الذاتية (CV) ",
        help_text="PDF أو Word بحد أقصى 10MB.",
    )
    bio = forms.CharField(
        widget=forms.Textarea(attrs={"rows": 3, "placeholder": "عرّف بنفسك..."}),
        required=False, label="نبذة تعريفية",
    )
    id_image = forms.ImageField(
        required=False,
        label="صورة البطاقة الشخصية *",
        help_text="صورة واضحة للبطاقة الشخصية . تستخدم للتوثيق فقط , قم بتغطية صورتك والرقم الوطني اذا تريد ",
    )
    email = forms.EmailField(
        required=False,
        label="البريد الإلكتروني ",
        widget=forms.EmailInput(attrs={"placeholder": "example@email.com", "dir": "ltr"}),
    )
    notes = forms.CharField(
        widget=forms.Textarea(attrs={"rows": 2, "placeholder": "ملاحظات إضافية..."}),
        required=False, label="ملاحظات إضافية",
    )

    def __init__(self, *args, require_id_image=True, require_email=False, **kwargs):
        super().__init__(*args, **kwargs)
        self._require_id_image = require_id_image
        if not require_id_image:
            self.fields["id_image"].label = "صورة البطاقة الشخصية (تحديث )"
        _configure_complete_profile_email(self, require_email)
        _apply_city_choices(self)

    def clean_cv_file(self):
        return _clean_cv_file(self.cleaned_data.get("cv_file"))

    def clean_id_image(self):
        return _clean_image_file(self.cleaned_data.get("id_image"), required=self._require_id_image)


class ProfessionalCompleteProfileForm(BaseWorkerCompleteProfileForm):
    """إكمال بيانات العامل المهني."""

    daily_rate = forms.DecimalField(
        max_digits=10, decimal_places=2, required=False, label="الأجر اليومي المتوقع (اختياري)",
        widget=forms.NumberInput(attrs={"placeholder": "مثال: 5000", "inputmode": "decimal"}),
    )


class AcademicCompleteProfileForm(BaseWorkerCompleteProfileForm):
    """إكمال بيانات الأكاديمي."""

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

    def clean_university(self):
        v = (self.cleaned_data.get("university") or "").strip()
        if len(v) < 2:
            raise forms.ValidationError("يرجى إدخال اسم الجامعة.")
        return v

    def clean_graduation_year(self):
        y = self.cleaned_data.get("graduation_year")
        if self.data.get("is_studying"):
            return None
        current = datetime.date.today().year
        if y is None:
            raise forms.ValidationError("سنة التخرج مطلوبة — أو حدد خيار «مازلت أدرس».")
        if y < 1960 or y > current:
            raise forms.ValidationError(f"سنة التخرج يجب أن تكون بين 1960 و {current}.")
        return y


class ShopCompleteProfileForm(forms.Form):
    """إكمال بيانات صاحب المحل بعد تسجيل الدخول."""

    description = forms.CharField(
        widget=forms.Textarea(attrs={"rows": 3, "placeholder": "صف نشاط محلك باختصار..."}),
        required=False, label="وصف المحل",
    )
    commercial_reg_no = forms.CharField(
        max_length=50, required=False, label="رقم السجل التجاري",
        widget=forms.TextInput(attrs={"placeholder": "اختياري", "dir": "ltr"}),
    )
    id_image = forms.ImageField(
        required=False, label="صورة البطاقة الشخصية *",
        help_text="صورة واضحة للمدير.",
    )
    email = forms.EmailField(
        required=False,
        label="البريد الإلكتروني ",
        widget=forms.EmailInput(attrs={"placeholder": "example@email.com", "dir": "ltr"}),
    )
    notes = forms.CharField(
        widget=forms.Textarea(attrs={"rows": 2, "placeholder": "ملاحظات إضافية..."}),
        required=False, label="ملاحظات إضافية",
    )

    def __init__(self, *args, require_id_image=True, require_email=False, **kwargs):
        super().__init__(*args, **kwargs)
        self._require_id_image = require_id_image
        if not require_id_image:
            self.fields["id_image"].label = "صورة البطاقة الشخصية (تحديث )"
        _configure_complete_profile_email(self, require_email)

    def clean_id_image(self):
        return _clean_image_file(self.cleaned_data.get("id_image"), required=self._require_id_image)


class InstitutionCompleteProfileForm(forms.Form):
    """إكمال بيانات المؤسسة التعليمية بعد تسجيل الدخول."""

    description = forms.CharField(
        widget=forms.Textarea(attrs={"rows": 3, "placeholder": "نبذة عن المؤسسة، المراحل التعليمية، البرامج..."}),
        required=False, label="نبذة / وصف المؤسسة",
    )
    commercial_reg_no = forms.CharField(
        max_length=50, required=False, label="رقم السجل التجاري / الترخيص",
        widget=forms.TextInput(attrs={"placeholder": "ترخيص وزارة التربية / التعليم العالي", "dir": "ltr"}),
    )
    id_image = forms.ImageField(
        required=False, label="صورة البطاقة الشخصية للمدير *",
        help_text="صورة واضحة للمسؤول للتوثيق.",
    )
    email = forms.EmailField(
        required=False,
        label="البريد الإلكتروني ",
        widget=forms.EmailInput(attrs={"placeholder": "example@email.com", "dir": "ltr"}),
    )
    notes = forms.CharField(
        widget=forms.Textarea(attrs={"rows": 2, "placeholder": "ملاحظات إضافية..."}),
        required=False, label="ملاحظات إضافية",
    )

    def __init__(self, *args, require_id_image=True, require_email=False, **kwargs):
        super().__init__(*args, **kwargs)
        self._require_id_image = require_id_image
        if not require_id_image:
            self.fields["id_image"].label = "صورة البطاقة الشخصية للمدير (تحديث )"
        _configure_complete_profile_email(self, require_email)

    def clean_id_image(self):
        return _clean_image_file(self.cleaned_data.get("id_image"), required=self._require_id_image)
# =====================================================================

# نماذج تصحيح البيانات وإعادة التوثيق (للمستخدم عند وجود ملاحظات من الدعم)

# =====================================================================


class WorkerCorrectionForm(forms.Form):
    """فورم تصحيح وتحديث بيانات العامل / الحرفي / الأكاديمي."""

    full_name = forms.CharField(label="الاسم الكامل", max_length=150, required=True)

    city = forms.ChoiceField(label="المدينة  ", choices=[], widget=forms.Select)

    district = forms.CharField(label="المديرية  ", max_length=100, required=False)

    gender = forms.ChoiceField(
        label="الجنس", choices=WorkerProfile.Gender.choices,
        widget=forms.RadioSelect, required=False,
    )

    national_id = forms.CharField(label="رقم البطاقة الشخصية", max_length=20, required=False)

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

    def __init__(self, *args, **kwargs):
        super().__init__(*args, **kwargs)
        _apply_city_choices(self)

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

    shop_name = forms.CharField(label="اسم المنشأة", max_length=150, required=True)

    full_name = forms.CharField(label="اسم  المدير", max_length=150, required=True)

    city = forms.ChoiceField(label="المدينة  ", choices=[], widget=forms.Select)

    address = forms.CharField(label="العنوان التفصيلي", max_length=255, required=False)

    latitude = forms.FloatField(widget=forms.HiddenInput(), required=False)

    longitude = forms.FloatField(widget=forms.HiddenInput(), required=False)

    commercial_reg_no = forms.CharField(label="رقم السجل التجاري", max_length=50, required=False)

    id_image = forms.ImageField(
        label="تحديث صورة البطاقة الشخصية للمالك",
        required=False,
        help_text="ارفع صورة واضحة للبطاقة الشخصية (JPG/PNG/WebP).",
    )

    def __init__(self, *args, **kwargs):
        super().__init__(*args, **kwargs)
        _apply_city_choices(self)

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


class InstitutionCorrectionForm(forms.Form):
    """فورم تصحيح وتحديث بيانات المؤسسة التعليمية."""

    institution_name = forms.CharField(label="اسم المؤسسة التعليمية", max_length=150, required=True)

    manager_name = forms.CharField(label="اسم المدير  ", max_length=150, required=True)

    city = forms.ChoiceField(label="المدينة", choices=[], widget=forms.Select)

    address = forms.CharField(label="العنوان التفصيلي", max_length=255, required=False)

    latitude = forms.FloatField(widget=forms.HiddenInput(), required=False)

    longitude = forms.FloatField(widget=forms.HiddenInput(), required=False)

    commercial_reg_no = forms.CharField(label="رقم الترخيص  ", max_length=50, required=False)

    id_image = forms.ImageField(
        label="تحديث صورة البطاقة الشخصية للمدير",
        required=False,
        help_text="ارفع صورة  للبطاقة الشخصية (JPG/PNG/WebP).",
    )

    def __init__(self, *args, **kwargs):
        super().__init__(*args, **kwargs)
        _apply_city_choices(self)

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


class RatingForm(forms.ModelForm):
    class Meta:
        from .models import Rating
        model = Rating
        fields = ["score", "reason", "comment"]
        widgets = {
            "score": forms.NumberInput(attrs={"min": 1, "max": 5}),
            "comment": forms.TextInput(attrs={"placeholder": "تعليق (اختياري)"}),
        }


class DeleteAccountRequestForm(forms.Form):
    """طلب حذف الحساب الذاتي مع اختيار قناة استلام رمز التأكيد."""

    delivery_method = forms.ChoiceField(
        choices=[("phone", " رسالة على الرقم "), ("email", "رسالة على البريد")],
        required=True,
        initial="phone",
        label="طريقة استلام رمز التأكيد",
        widget=forms.RadioSelect,
    )
    reason = forms.CharField(
        required=False,
        max_length=255,
        label="سبب حذف الحساب (اختياري)",
        widget=forms.TextInput(attrs={
            "placeholder": "اذكر السبب باختصار إن رغبت (اختياري)",
            "class": "form-control",
        }),
    )

    def __init__(self, *args, has_email=False, **kwargs):
        super().__init__(*args, **kwargs)
        if not has_email:
            self.fields["delivery_method"].choices = [("phone", "رسالة على جوالي")]
