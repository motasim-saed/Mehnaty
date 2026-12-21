"""أدوات مساعدة لضغط الصور وتحويلها إلى WebP لتقليل الحجم."""

import os
import re
from io import BytesIO

from django.core.files.base import ContentFile
from django.core.files.uploadedfile import InMemoryUploadedFile
from PIL import Image

_ARABIC_DIACRITICS_RE = re.compile(
    r"[\u0610-\u061A\u064B-\u065F\u0670\u06D6-\u06DC\u06DF-\u06E4\u06E7\u06E8\u06EA-\u06ED\u0640]"
)
_CITY_WS_RE = re.compile(r"\s+")


def strip_arabic_diacritics(text):
    """إزالة التشكيلات العربية وتنظيف المسافات من النص."""
    if not text:
        return ""
    cleaned = _ARABIC_DIACRITICS_RE.sub("", str(text))
    return _CITY_WS_RE.sub(" ", cleaned).strip()


def normalize_city_for_compare(text):
    """تطبيع اسم المدينة للمقارنة (إزالة التشكيل وتوحيد الألف والتاء المربوطة)."""
    cleaned = strip_arabic_diacritics(text)
    if not cleaned:
        return ""
    cleaned = re.sub(r"[أإآٱ]", "ا", cleaned)
    cleaned = cleaned.replace("ة", "ه").replace("ى", "ي")
    return cleaned.lower()


def clean_and_register_city(city_name):
    """إزالة التشكيلات عن اسم المدينة وحفظها في جدول المدن عند عدم وجودها."""
    cleaned = strip_arabic_diacritics(city_name)
    if not cleaned:
        return ""
    try:
        from .models import City

        target_norm = normalize_city_for_compare(cleaned)
        for existing in City.objects.only("id", "name"):
            if normalize_city_for_compare(existing.name) == target_norm:
                return existing.name
        City.objects.get_or_create(name=cleaned)
    except Exception:
        pass
    return cleaned


def compress_image_to_webp(uploaded_file, max_dimension=1280, quality=80):
    """
    تحويل أي صورة مرفوعة (JPG/PNG/...) إلى WebP مضغوطة بحجم أقل.

    - تصغير الأبعاد بحيث لا يتجاوز أكبر ضلع max_dimension مع الحفاظ على النسبة.
    - تحويل RGBA/P إلى RGB عند الحاجة.
    - إرجاع ملف جديد جاهز للحفظ في ImageField (بامتداد .webp).

    :param uploaded_file: ملف مرفوع من request.FILES أو ContentFile
    :param max_dimension: أكبر عرض/طول مسموح (الافتراضي 1280)
    :param quality: جودة WebP من 1-100 (الافتراضي 80 — توازن ممتاز حجم/جودة)
    :return: InMemoryUploadedFile بصيغة webp أو الملف الأصلي إذا تعذر التحويل
    """
    if not uploaded_file:
        return uploaded_file

    # تجاهل الملفات التي هي أصلاً ليست صوراً (مثل PDF للسيرة الذاتية)
    content_type = getattr(uploaded_file, "content_type", "") or ""
    name = getattr(uploaded_file, "name", "") or "upload"
    ext = os.path.splitext(name)[1].lower()
    is_image = content_type.startswith("image/") or ext in (
        ".jpg", ".jpeg", ".png", ".bmp", ".tiff", ".tif", ".gif", ".webp",
    )
    if not is_image:
        return uploaded_file

    # إذا كان webp أصلاً وحجمه صغير، أعده كما هو
    if ext == ".webp" and getattr(uploaded_file, "size", 0) and uploaded_file.size < 300 * 1024:
        return uploaded_file

    try:
        # قراءة الصورة
        if hasattr(uploaded_file, "seek"):
            try:
                uploaded_file.seek(0)
            except Exception:
                pass
        image = Image.open(uploaded_file)

        # معالجة الصور المتحركة: نأخذ أول إطار فقط لتوفير الحجم
        try:
            image.seek(0)
        except Exception:
            pass

        # توحيد نظام الألوان (WebP يدعم RGB/RGBA لكن P/L تحتاج تحويل)
        if image.mode in ("P", "L", "CMYK"):
            image = image.convert("RGB")
        elif image.mode == "LA":
            # دمج ألفا مع خلفية بيضاء لتقليل الحجم
            bg = Image.new("RGB", image.size, (255, 255, 255))
            bg.paste(image.convert("RGB"), mask=image.split()[-1])
            image = bg

        # تصغير الأبعاد مع الحفاظ على النسبة
        w, h = image.size
        largest = max(w, h)
        if largest > max_dimension:
            ratio = max_dimension / float(largest)
            new_size = (int(w * ratio), int(h * ratio))
            image = image.resize(new_size, Image.LANCZOS)

        # حفظ كـ WebP في الذاكرة
        buffer = BytesIO()
        save_kwargs = {"format": "WEBP", "quality": quality, "method": 6}
        # الحفاظ على الشفافية إن وجدت
        if image.mode == "RGBA":
            save_kwargs["lossless"] = False
        image.save(buffer, **save_kwargs)
        buffer.seek(0)

        base_name = os.path.splitext(os.path.basename(name))[0] or "image"
        # تنظيف الاسم من رموز غير آمنة
        safe_base = "".join(c for c in base_name if c.isalnum() or c in ("-", "_")) or "image"
        new_name = f"{safe_base}.webp"
        size = buffer.getbuffer().nbytes

        return InMemoryUploadedFile(
            file=buffer,
            field_name=getattr(uploaded_file, "field_name", None),
            name=new_name,
            content_type="image/webp",
            size=size,
            charset=None,
        )
    except Exception:
        # عند أي فشل نعيد الملف الأصلي ولا نكسر التسجيل
        try:
            if hasattr(uploaded_file, "seek"):
                uploaded_file.seek(0)
        except Exception:
            pass
        return uploaded_file


def compress_profile_images(profile, quality=80, max_dimension=1280):
    """
    ضغط صورة البطاقة (id_image) وتحويلها إلى webp.
    تُستدعى من WorkerProfile.save() لضمان الضغط حتى عند الرفع من الأدمن.
    """
    for field_name in ("id_image",):
        field_file = getattr(profile, field_name, None)
        if not field_file or not getattr(field_file, "name", None):
            continue
        # تخطّي الملفات المحفوظة مسبقاً بصيغة webp
        if str(field_file.name).lower().endswith(".webp"):
            continue
        try:
            # field_file.file قد يكون File مفتوح — نمرره للضغط
            raw = field_file.file
            raw.seek(0)
            # نحتاج اسماً و content_type للضغط
            raw.name = field_file.name
            compressed = compress_image_to_webp(
                raw, max_dimension=max_dimension, quality=quality
            )
            if compressed is not raw:
                # احفظ بدون استدعاء save() متكرر
                field = profile._meta.get_field(field_name)
                # توليد اسم جديد داخل مجلد upload_to
                upload_to = field.upload_to
                if callable(upload_to):
                    new_path = upload_to(profile, compressed.name)
                else:
                    new_path = os.path.join(str(upload_to), compressed.name)
                field_file.save(new_path, ContentFile(compressed.read()), save=False)
        except Exception:
            continue
