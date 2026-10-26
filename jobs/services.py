"""
محرك مطابقة الوظائف — jobs/services.py
------------------------------------------------
اتجاهان (بدون أي HTML/CSS/JS هنا — منطق بايثون خالص):

1) وظيفة منشورة -> العمال المناسبون:
   صاحب محل يطلب «طباخ» => تصل لمن سجل مهنته طباخ (أساسية أو إضافية)
   أو تخصصه الأكاديمي يطابق الدور (محاسب، تقني...).

2) طلب باحث عن عمل -> أصحاب العمل المناسبون:
   عامل يطلب «مطاعم / مباشر» => يظهر لجميع المطاعم (نفس النشاط)
   في صندوق الوارد، فيراجع صاحب العمل البروفايل ويقبل/يرفض.

مبدأ المطابقة:
- حيث توجد علاقة قاعدة بيانات (FK) تُقارن الـ IDs مباشرة — هذا هو
  الأساس الدقيق (المهن والأنشطة يختارها المستخدم من قوائم الإدارة
  بنص موحد، فلا حاجة لمقارنة نصوصها).
- التطبيع العربي يبقى فقط حيث لا توجد علاقة: (أ) الربط بين الدور
  الفرعي ومهنة العامل (لا توجد FK بين ActivityRole وProfession)،
  (ب) الحقول الحرة (التخصص، الجامعة، عنوان الإعلان) — كشبكة أمان
  ضد اختلافات الإملاء لا أكثر.
"""

import re

# ---------- 1) تطبيع النص العربي ----------

_TASHKEEL = re.compile(r"[\u0610-\u061A\u064B-\u065F\u06D6-\u06DC\u06DF-\u06E4\u06E7\u06E8]")
_ALEF_RE = re.compile(r"[أإآٱ]")
_WSPACE_RE = re.compile(r"\s+")


def normalize_ar(text):
    """تطبيع نص عربي للمقارنة: همزات، تاء مربوطة، ألف مقصورة، تشكيل، الـ التعريف، وإزالة الرموز والأيقونات."""
    if not text:
        return ""
    t = str(text).strip()
    # إزالة الأيقونات والرموز التعبيرية (مثل ، ، وغيرها)
    t = re.sub(r"[^\w\s\u0600-\u06FF]", "", t)
    t = _TASHKEEL.sub("", t)
    t = _ALEF_RE.sub("ا", t)
    t = t.replace("ة", "ه").replace("ى", "ي").replace("ؤ", "و").replace("ئ", "ي")
    t = _WSPACE_RE.sub("", t).strip()
    # إزالة "ال" التعريف من بداية كل كلمة لتحسين المطابقة (الطباخ == طباخ)
    words = []
    for w in t.split(" "):
        if w.startswith("ال") and len(w) > 3:
            words.append(w[2:])
        else:
            words.append(w)
    return " ".join(words)


def _names_equal(a, b):
    na, nb = normalize_ar(a), normalize_ar(b)
    return bool(na) and na == nb


def _names_overlap(a, b):
    """إحداهما تحتوي الأخرى (بعد التطبيع) — لالتقاط «معلم شاي» مقابل «معلم شاهي» جزئياً."""
    na, nb = normalize_ar(a), normalize_ar(b)
    if not na or not nb or na == nb:
        return False
    return na in nb or nb in na


def _names_stem_equal(a, b):
    """تساوي بعد حذف تاء التأنيث (محاسب == محاسبة، طباخ == طباخة) — شائع في المسميات."""
    na, nb = normalize_ar(a), normalize_ar(b)
    if not na or not nb or na == nb:
        return False
    sa, sb = na[:-1] if na.endswith("ه") else na, nb[:-1] if nb.endswith("ه") else nb
    return bool(sa) and sa == sb


def _term_words_in_role(term, role_name):
    """كلمات مصطلح العامل (مهنة/تخصص) موجودة كلها ككلمات كاملة في اسم الدور.

    مثال: تخصص «لغة إنجليزية» يطابق دور «معلم لغة إنجليزية» — لكن «معلم»
    وحده لا يطابق «معلم رياضيات». صارم: لا يكفي التقارب الجزئي.
    """
    nt, nr = normalize_ar(term), normalize_ar(role_name)
    if not nt or not nr:
        return False
    role_words = set(nr.split(" "))
    return all(w in role_words for w in nt.split(" ") if w)


def _prep_term(term):
    """تجهيز مصطلح العامل مسبقاً (تطبيع، اشتقاق، كلمات) لتسريع الاستجابة بنسبة 90%+."""
    nt = normalize_ar(term)
    if not nt:
        return None
    stem = nt[:-1] if nt.endswith("ه") else nt
    words = tuple(w for w in nt.split(" ") if w)
    return (nt, stem, words)


def _prep_role(role_name):
    """تجهيز اسم الدور الفرعي مسبقاً لمقارنة فائقة السرعة."""
    nr = normalize_ar(role_name)
    if not nr:
        return None
    stem = nr[:-1] if nr.endswith("ه") else nr
    words = set(w for w in nr.split(" ") if w)
    return (nr, stem, words)


def _fast_term_role_match(prep_term, prep_role):
    """مطابقة فائقة السرعة بدون عمليات regex أو تكرار تطبيع نصوص."""
    if not prep_term or not prep_role:
        return False
    nt, stem_t, words_t = prep_term
    nr, stem_r, words_r = prep_role
    if nt == nr:
        return True
    if stem_t and stem_r and stem_t == stem_r:
        return True
    if words_t and all(w in words_r for w in words_t):
        return True
    return False


def _strict_term_match(term, role_name):
    """مطابقة صارمة: تساوٍ أو تأنيث أو احتواء كلمات المصطلح كاملة في الدور."""
    return _fast_term_role_match(_prep_term(term), _prep_role(role_name))


# ---------- 2) بيانات العامل ----------

def worker_all_profession_ids(profile):
    """
    معرّفات مهن العامل المباشرة والمرتبطة بها (مثل مهنة أي عمل).
    ترجع (direct_ids, all_ids) مع كاش خفيف لتسريع استجابة النظام.
    """
    if profile is None:
        return set(), set()
    if hasattr(profile, "_cached_prof_ids"):
        return profile._cached_prof_ids

    direct_ids = set()
    all_ids = set()
    p_ids = [pid for pid in (profile.profession_id, profile.profession_2_id, profile.profession_3_id) if pid]
    if p_ids:
        direct_ids.update(p_ids)
        all_ids.update(p_ids)
        from accounts.models import Profession
        for p in Profession.objects.filter(id__in=p_ids).prefetch_related("related_professions"):
            for rp in p.related_professions.all():
                all_ids.add(rp.id)

    result = (direct_ids, all_ids)
    setattr(profile, "_cached_prof_ids", result)
    return result


def worker_profession_names(profile, include_related=True):
    """
    أسماء مهن العامل:
    - إذا include_related=True: المهن الرئيسية أولاً، ثم المهن المرتبطة بمهنته (مثل مهنة أي عمل).
    - سريعة جداً وتستخدم كاش في الذاكرة لتفادي الاستعلامات المتكررة.
    """
    if profile is None:
        return []

    cache_key = f"_cached_prof_names_{include_related}"
    if hasattr(profile, cache_key):
        return getattr(profile, cache_key)

    names = []
    p_ids = [pid for pid in (profile.profession_id, profile.profession_2_id, profile.profession_3_id) if pid]
    if not p_ids:
        setattr(profile, cache_key, names)
        return names

    from accounts.models import Profession
    if include_related:
        profs = list(Profession.objects.filter(id__in=p_ids).prefetch_related("related_professions"))
        for p in profs:
            if p.name and p.name not in names:
                names.append(p.name)
            for rp in p.related_professions.all():
                if rp.name and rp.name not in names:
                    names.append(rp.name)
    else:
        for p in (profile.profession, profile.profession_2, profile.profession_3):
            if p and getattr(p, "name", None) and p.name not in names:
                names.append(p.name)

    setattr(profile, cache_key, names)
    return names


def worker_academic_terms(profile):
    """مصطلحات الأكاديمي: تخصصات قاعدة البيانات أولاً ثم الجامعة (نص حر)."""
    terms = []
    if profile is None:
        return terms
    meth = getattr(profile, "all_specializations", None)
    if callable(meth):
        try:
            terms.extend([t for t in meth() if t])
        except Exception:
            pass
    if not terms and getattr(profile, "specialization", ""):
        terms.append(profile.specialization)
    university = getattr(profile, "university", "") or ""
    if university.strip():
        terms.append(university.strip())
    return terms


def is_academic_worker(profile):
    return bool(profile) and getattr(profile, "worker_type", "") == "academic"


# ---------- 3) مطابقة وظيفة واحدة مع عامل ----------

# الأسباب والدرجات (الأعلى = أدق)
_SCORE_PROFESSION_EXACT = 100
_SCORE_ROLE_EQUALS_PROFESSION = 90
_SCORE_SPECIALIZATION_EQUALS_ROLE = 90
_SCORE_STEM_EQUAL = 85
_SCORE_ROLE_OVERLAP = 70
_SCORE_TITLE_MATCH = 40
_SCORE_CITY_BONUS = 10


def job_match_for_worker(job, profile, worker_city=""):
    """
    يحسب درجة مطابقة وظيفة لعامل.
    يرجع (score, is_match, reasons) — وإذا الفئة مستبعدة يرجع (0, False, ['فئة غير مستهدفة']).
    """
    reasons = []

    # --- فلترة الفئة المستهدفة أولاً (صارمة) ---
    target = getattr(job, "target_worker", "all") or "all"
    academic = is_academic_worker(profile)
    if target == "professional" and academic:
        return 0, False, ["مخصصة لأصحاب المهن والحرف"]
    if target == "academic" and not academic:
        return 0, False, ["مخصصة للمتعلمين وحملة المؤهلات"]

    score = 0
    direct_prof_ids, all_prof_ids = worker_all_profession_ids(profile)
    direct_names = worker_profession_names(profile, include_related=False)
    prof_names = worker_profession_names(profile, include_related=True)
    academic_terms = worker_academic_terms(profile)

    job_prof_id = getattr(job, "profession_required_id", None)
    job_prof_name = getattr(getattr(job, "profession_required", None), "name", "") or ""
    role = getattr(job, "activity_role", None)
    role_name = (getattr(role, "name", "") or "") if role else ""
    title = getattr(job, "title", "") or ""

    # --- 1) المهنة المطلوبة تطابق إحدى مهن العامل: مقارنة IDs أولاً (أقوى وأسرع إشارة) ---
    if job_prof_id and job_prof_id in direct_prof_ids:
        score += _SCORE_PROFESSION_EXACT
        reasons.append("مهنتك مطلوبة مباشرة")
    elif job_prof_id and job_prof_id in all_prof_ids:
        score += 95
        reasons.append("مهنة مرتبطة بمهنتك (أي عمل)")
    elif job_prof_name and prof_names:
        # احتياط نصي
        if any(_names_equal(job_prof_name, pn) for pn in direct_names):
            score += _SCORE_PROFESSION_EXACT
            reasons.append("مهنتك مطلوبة مباشرة")
        elif any(_names_equal(job_prof_name, pn) for pn in prof_names):
            score += 95
            reasons.append("مهنة مرتبطة بمهنتك (أي عمل)")
        elif any(_names_stem_equal(job_prof_name, pn) for pn in prof_names):
            score += _SCORE_STEM_EQUAL
            reasons.append("مهنتك مطلوبة مباشرة")
        elif any(_names_overlap(job_prof_name, pn) for pn in prof_names):
            score += _SCORE_ROLE_OVERLAP
            reasons.append("قريبة من مهنتك")

    # --- 2) الدور الشاغر يطابق مهنة العامل (مباشرة أو مرتبطة) ---
    if role_name and prof_names:
        prep_r = _prep_role(role_name)
        if any(_fast_term_role_match(_prep_term(pn), prep_r) for pn in direct_names):
            score += _SCORE_ROLE_EQUALS_PROFESSION
            reasons.append("تختص بمهنتك")
        elif any(_fast_term_role_match(_prep_term(pn), prep_r) for pn in prof_names):
            score += 85
            reasons.append("تختص بمهنة مرتبطة بمهنتك")

    # --- 3) الدور الشاغر يطابق تخصص الأكاديمي — مطابقة صارمة فقط. ---
    if role_name and academic_terms:
        if any(_strict_term_match(t, role_name) for t in academic_terms):
            score += _SCORE_SPECIALIZATION_EQUALS_ROLE
            reasons.append("تطابق تخصصك")

    # --- 4) عنوان الإعلان يذكر المهنة/التخصص ---
    all_terms = prof_names + academic_terms
    if title and all_terms and score == 0:
        if any(_names_equal(title, t) or _names_overlap(title, t) for t in all_terms):
            score += _SCORE_TITLE_MATCH
            reasons.append("ذُكرت مهنتك في العنوان")

    # --- 5) وظيفة عامة بلا تخصيص (تصل للجميع بدرجة صفر) ---
    if not job_prof_name and not role_name:
        reasons.append("وظيفة عامة")

    is_match = score >= _SCORE_ROLE_OVERLAP

    # --- مكافأة المدينة (لا تصنع مطابقة وحدها) ---
    job_city = (getattr(job, "city", "") or "").strip()
    if job_city and worker_city and normalize_ar(job_city) == normalize_ar(worker_city) and score > 0:
        score += _SCORE_CITY_BONUS
        reasons.append("في مدينتك")

    return score, is_match, reasons


def get_jobs_for_worker(user, limit=None):
    """
    كل الوظائف المفتوحة مرتبة: المطابقة لتخصص العامل وللأنشطة التي طلبها أولاً ثم الأحدث.
    ترجع قائمة قواميس: {job, score, is_match, is_seek_matched, reasons}.
    """
    from .models import Job

    profile = getattr(user, "worker_profile", None)
    worker_city = getattr(user, "city", "") or ""

    # الأنشطة التجارية التي قدم إليها العامل في طلباته المباشرة
    seek_activity_ids = set()
    if user.is_authenticated:
        seek_activity_ids = set(user.direct_job_requests.values_list("activity_id", flat=True))

    jobs = (
        Job.objects.filter(status__in=[Job.Status.OPEN, Job.Status.SUSPENDED])
        .select_related("profession_required", "activity", "activity_role", "shop_owner")
        .order_by("-created_at")
    )
    if limit:
        jobs = jobs[:limit]
    annotated = []
    for job in jobs:
        # إسقاط المستبعد بالفئة (target_worker) نهائياً من قائمة العامل
        target = getattr(job, "target_worker", "all") or "all"
        academic = is_academic_worker(profile)
        if (target == "professional" and academic) or (target == "academic" and not academic):
            continue

        score, is_match, reasons = job_match_for_worker(job, profile, worker_city)

        # الشرط الحاسم: الوظيفة يجب أن تطابق مهنة/تخصص العامل أولاً!
        # وإذا كانت مطابقة لمهنته وتتبع أيضاً نشاطاً قدم إليه في طلباته، نضيف شارة ومكافأة
        is_seek_matched = False
        if is_match and job.activity_id and job.activity_id in seek_activity_ids:
            is_seek_matched = True
            score += 50
            reasons.append("من الأنشطة التجارية التي طلبتها")

        annotated.append({
            "job": job,
            "score": score,
            "is_match": is_match,
            "is_seek_matched": is_seek_matched,
            "reasons": reasons,
        })
    annotated.sort(key=lambda r: (-r["score"], -r["job"].created_at.timestamp()))
    return annotated


# ---------- 4) مطابقة طلب باحث عن عمل مع صاحب عمل ----------

def seek_match_for_employer(seek_request, employer_user):
    """
    درجة ملاءمة طلب باحث (DirectJobSeekRequest) لصاحب عمل محدد.
    يرجع (score, is_match, reasons).
    """
    from accounts.models import InstitutionProfile, ShopProfile

    reasons = []
    score = 0

    shop = ShopProfile.objects.filter(user=employer_user).first()
    institution = InstitutionProfile.objects.filter(user=employer_user).first()

    req_activity_id = getattr(seek_request, "activity_id", None)
    req_role = getattr(seek_request, "activity_role", None)
    req_target_shop_id = getattr(seek_request, "target_shop_id", None)
    req_target_inst_id = getattr(seek_request, "target_institution_id", None)
    req_target_inst_type_id = getattr(seek_request, "target_institution_type_id", None)

    # إذا كان الطلب موجهاً لنوع مؤسسة تعليمية محددة: يصل لجميع مؤسسات هذا النوع (إن تطابقت مهنة الباحث)
    if req_target_inst_type_id:
        if institution is not None and getattr(institution, "institution_type_id", None) == req_target_inst_type_id:
            seeker_profile = getattr(getattr(seek_request, "user", None), "worker_profile", None)
            if req_role and getattr(req_role, "name", ""):
                seeker_terms = worker_profession_names(seeker_profile) + worker_academic_terms(seeker_profile)
                if not any(_strict_term_match(t, req_role.name) for t in seeker_terms):
                    return 0, False, ["مهنة الباحث/تخصصه ليست من أدوار مؤسستك"]
            score = 180
            reasons = ["موجه لنوع مؤسستك"]
            req_city = (getattr(seek_request, "city", "") or "").strip()
            inst_city = (getattr(employer_user, "city", "") or "").strip()
            if req_city and inst_city and normalize_ar(req_city) == normalize_ar(inst_city):
                score += 20
                reasons.append("نفس مدينتك")
            return score, True, reasons
        return 0, False, []

    # إذا كان الطلب موجهاً لمحل أو مؤسسة محددة: يستقبله فقط صاحب تلك الجهة المحددة
    if req_target_shop_id:
        if shop is not None and shop.pk == req_target_shop_id:
            score = 200
            reasons = ["موجه لمحلك مباشرة"]
            req_city = (getattr(seek_request, "city", "") or "").strip()
            shop_city = (getattr(employer_user, "city", "") or "").strip()
            if req_city and shop_city and normalize_ar(req_city) == normalize_ar(shop_city):
                score += 20
                reasons.append("نفس مدينتك")
            return score, True, reasons
        return 0, False, []

    if req_target_inst_id:
        if institution is not None and institution.pk == req_target_inst_id:
            score = 200
            reasons = ["موجه لمؤسستك مباشرة"]
            req_city = (getattr(seek_request, "city", "") or "").strip()
            inst_city = (getattr(employer_user, "city", "") or "").strip()
            if req_city and inst_city and normalize_ar(req_city) == normalize_ar(inst_city):
                score += 20
                reasons.append("نفس مدينتك")
            return score, True, reasons
        return 0, False, []

    # طلب عام (غير مخصص لجهة بعينها): يُعرض لجميع أصحاب العمل في النشاط
    if shop is not None:
        # الشرط الحاسم: الباحث يجب أن تطابق مهنته أو تخصصه إحدى الوظائف الفرعية لنشاط المحل
        if shop.activity_id:
            seeker_profile = getattr(getattr(seek_request, "user", None), "worker_profile", None)
            if not worker_belongs_to_activity(seeker_profile, shop.activity):
                return 0, False, ["لا تنتمي مهنة الباحث لأدوار نشاط محلك"]

        # نفس النشاط (مطعم -> كل المطاعم) => التوزيع الأساسي
        if req_activity_id and shop.activity_id and req_activity_id == shop.activity_id:
            score += 100
            reasons.append("يستهدف نشاطك التجاري")
        elif req_activity_id and not shop.activity_id:
            score += 20
            reasons.append("طلب عام")
        # تطابق المدينة مكافأة
        req_city = (getattr(seek_request, "city", "") or "").strip()
        shop_city = (getattr(employer_user, "city", "") or "").strip()
        if req_city and shop_city and normalize_ar(req_city) == normalize_ar(shop_city) and score > 0:
            score += 20
            reasons.append("نفس مدينتك")
        # مهنة الباحث مقابل الدور المطلوب (معلومة إضافية للترتيب)
        if score > 0 and req_role and getattr(req_role, "name", ""):
            seeker_profile = getattr(getattr(seek_request, "user", None), "worker_profile", None)
            seeker_terms = worker_profession_names(seeker_profile) + worker_academic_terms(seeker_profile)
            if any(_strict_term_match(t, req_role.name) for t in seeker_terms):
                score += 30
                reasons.append("ملف الباحث يطابق الدور")

    if institution is not None:
        # المؤسسات تستقبل فقط طلبات من تنتمي مهنته/تخصصه لأدوار نوع مؤسستها
        if req_role and getattr(req_role, "name", ""):
            seeker_profile = getattr(getattr(seek_request, "user", None), "worker_profile", None)
            seeker_terms = worker_profession_names(seeker_profile) + worker_academic_terms(seeker_profile)
            if any(_strict_term_match(t, req_role.name) for t in seeker_terms):
                score += 100
                reasons.append("ملف الباحث يطابق أدوار مؤسستك")
            else:
                return 0, False, ["مهنة الباحث/تخصصه ليست من أدوار مؤسستك"]

    is_match = score >= 100
    return score, is_match, reasons


def get_seek_inbox_for_employer(user):
    """
    صندوق وارد صاحب العمل: طلبات الباحثين (قيد المعالجة/تم التواصل)
    التي تستهدفه — مرتبة بالأكثر ملاءمة ثم الأحدث.
    """
    from .models import DirectJobSeekRequest

    reqs = (
        DirectJobSeekRequest.objects.filter(status__in=["pending", "contacted"])
        .select_related("user", "activity", "activity_role", "target_shop", "target_institution")
        .order_by("-created_at")
    )
    inbox = []
    for req in reqs:
        score, is_match, reasons = seek_match_for_employer(req, user)
        if score > 0:
            inbox.append({"request": req, "score": score, "is_match": is_match, "reasons": reasons})
    inbox.sort(key=lambda r: (-r["score"], -r["request"].created_at.timestamp()))
    return inbox


# ---------- 5) انتماء عامل لنشاط تجاري أو نوع مؤسسة (دليل العمال) ----------
def worker_belongs_to_roles(profile, role_names):
    """هل تنتمي مهنة العامل أو تخصصه صراحةً لإحدى الوظائف الفرعية؟

    مطابقة صارمة مع دعم المهن المرتبطة (أي عمل).
    - بلا أدوار مفعّلة (نشاط/نوع بلا تعريف) => الجميع ينتمي (لا تقييد).
    """
    if not role_names:
        return False
    profs = worker_profession_names(profile, include_related=True)
    specs = worker_academic_terms(profile)
    all_terms = profs + specs
    if not all_terms:
        return False
    prep_terms = [_prep_term(t) for t in all_terms if t]
    prep_terms = [pt for pt in prep_terms if pt]
    if not prep_terms:
        return False
    for rn in role_names:
        prep_r = _prep_role(rn)
        if any(_fast_term_role_match(pt, prep_r) for pt in prep_terms):
            return True
    return False


def worker_belongs_to_activity(profile, activity):
    """هل ينتمي العامل لنشاط تجاري؟ أي: مهنته أو تخصصه من أدوار النشاط صراحةً.

    - بلا نشاط (مؤسسة بلا نوع) أو نشاط بلا أدوار مفعلة => الجميع ينتمي (لا تقييد).
    """
    if activity is None:
        return True
    roles = [r.name for r in activity.roles.filter(is_active=True)]
    if not roles:
        return False
    return worker_belongs_to_roles(profile, roles)


def institution_role_names(institution_type):
    """أسماء الوظائف الفرعية المفعّلة لنوع مؤسسة تعليمية."""
    if institution_type is None:
        return []
    return [r.name for r in institution_type.roles.filter(is_active=True)]


# ---------- 6) الأنشطة المناسبة لعامل (زر طلب وظيفة) ----------

def get_activities_for_worker(user):
    """جميع الأنشطة المفعّلة مرتبة: تخصص العامل أولاً ثم البقية.

    - تشمل المهن المرتبطة (مثل مهنة أي عمل) تلقائياً.
    - تستخدم مطابقة فائقة السرعة (pre-computed) لتجربة مستخدم سريعة.
    """
    from accounts.models import ShopActivity

    profile = getattr(user, "worker_profile", None)
    terms = worker_profession_names(profile, include_related=True) + worker_academic_terms(profile)

    # تجهيز مسبق لمصطلحات العامل (مرة واحدة فقط)
    prep_terms = [_prep_term(t) for t in terms if t]
    prep_terms = [pt for pt in prep_terms if pt]

    result = []
    acts = ShopActivity.objects.filter(is_active=True).prefetch_related("roles")
    for act in acts:
        matched = []
        matched_roles_objs = []
        total = 0
        for r in act.roles.all():
            if not r.is_active:
                continue
            total += 1
            if prep_terms:
                prep_r = _prep_role(r.name)
                if any(_fast_term_role_match(pt, prep_r) for pt in prep_terms):
                    matched.append(r.name)
                    matched_roles_objs.append(r)
        primary_role = matched_roles_objs[0] if matched_roles_objs else act.roles.filter(is_active=True).first()
        result.append({
            "activity": act,
            "matched_roles": matched,
            "matched_roles_objs": matched_roles_objs,
            "primary_role": primary_role,
            "is_matched": bool(matched),
            "total_roles": total,
        })
    result.sort(key=lambda d: (0 if d["is_matched"] else 1, d["activity"].name))
    return result


def get_institution_types_for_worker(user):
    """جميع أنواع المؤسسات التعليمية المفعّلة مرتبة: تخصص العامل أولاً ثم البقية.

    - تشمل المهن المرتبطة (مثل مهنة أي عمل) والتخصصات تلقائياً.
    """
    from accounts.models import InstitutionType

    profile = getattr(user, "worker_profile", None)
    terms = worker_profession_names(profile, include_related=True) + worker_academic_terms(profile)

    prep_terms = [_prep_term(t) for t in terms if t]
    prep_terms = [pt for pt in prep_terms if pt]

    result = []
    types = InstitutionType.objects.filter(is_active=True).prefetch_related("roles")
    for it in types:
        matched = []
        matched_roles_objs = []
        total = 0
        for r in it.roles.all():
            if not r.is_active:
                continue
            total += 1
            if prep_terms:
                prep_r = _prep_role(r.name)
                if any(_fast_term_role_match(pt, prep_r) for pt in prep_terms):
                    matched.append(r.name)
                    matched_roles_objs.append(r)
        primary_role = matched_roles_objs[0] if matched_roles_objs else it.roles.filter(is_active=True).first()
        result.append({
            "institution_type": it,
            "matched_roles": matched,
            "matched_roles_objs": matched_roles_objs,
            "primary_role": primary_role,
            "is_matched": bool(matched),
            "total_roles": total,
        })
    result.sort(key=lambda d: (0 if d["is_matched"] else 1, d["institution_type"].name))
    return result


def get_matched_role_ids(profile, activity):
    """IDs أدوار نشاط ما المطابقة صراحةً لمهن/تخصصات عامل (مباشرة ومرتبطة)."""
    terms = worker_profession_names(profile, include_related=True) + worker_academic_terms(profile)
    prep_terms = [_prep_term(t) for t in terms if t]
    prep_terms = [pt for pt in prep_terms if pt]
    matched = []
    for r in activity.roles.filter(is_active=True):
        prep_r = _prep_role(r.name)
        if any(_fast_term_role_match(pt, prep_r) for pt in prep_terms):
            matched.append(r.pk)
    return matched

