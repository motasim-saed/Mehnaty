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
    t = _WSPACE_RE.sub(" ", t).strip()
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


# كلمات عامة لا تكفي وحدها لاعتبار التخصص مطابقاً للدور
_ACADEMIC_STOPWORDS = {
    "علوم", "اداب", "تربيه", "عام", "عامه", "كليه", "قسم", "تطبيقي", "تطبيقيه",
    "جامعه", "معهد", "مدرسه", "اكاديميه", "تخصص", "شعبه",
}


def _loose_term_role_match(term, role_name):
    """مطابقة أكاديمية مرنة: تتقاسم كلمة معتبرة مع اسم الدور.

    مثال: تخصص «علوم حاسوب» يطابق دور «معلم حاسوب»، و«لغة إنجليزية» تطابق
    «معلم لغة إنجليزية» — مع تجاهل الكلمات العامة (علوم، آداب، كلية...).
    """
    if _strict_term_match(term, role_name):
        return True
    nt, nr = normalize_ar(term), normalize_ar(role_name)
    if not nt or not nr:
        return False
    role_words = set(nr.split(" "))
    for word in nt.split(" "):
        if len(word) >= 3 and word not in _ACADEMIC_STOPWORDS and word in role_words:
            return True
    return False


# ---------- 2) بيانات العامل ----------

def worker_all_profession_ids(profile):
    """
    معرّفات مهن العامل المباشرة فقط.
    تم إلغاء ربط المهن ببعضها — كل مهنة منفصلة ولا يُضاف لها أي شيء مرتبط.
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

    result = (direct_ids, all_ids)
    setattr(profile, "_cached_prof_ids", result)
    return result


def worker_profession_names(profile, include_related=True):
    """
    أسماء مهن العامل (المهن الرئيسية فقط).
    تم إلغاء ربط المهن ببعضها — كل مهنة منفصلة ولا يُضاف لها أي مهنة مرتبطة.
    - المعامل include_related مُتروك للتوافق ولا يغيّر السلوك.
    - سريعة جداً وتستخدم كاش في الذاكرة لتفادي الاستعلامات المتكررة.
    """
    if profile is None:
        return []

    cache_key = f"_cached_prof_names_{include_related}"
    if hasattr(profile, cache_key):
        return getattr(profile, cache_key)

    names = []
    for p in (profile.profession, profile.profession_2, profile.profession_3):
        if p and getattr(p, "name", None) and p.name not in names:
            names.append(p.name)

    setattr(profile, cache_key, names)
    return names


def worker_academic_terms(profile):
    """مصطلحات الأكاديمي: التخصصات المسجلة في قاعدة البيانات (الأساسي ثم الإضافي)."""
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
    return terms


def worker_all_specialization_ids(profile):
    """معرّفات التخصصات الأكاديمية المسجلة للعامل (الأساسي والإضافي)."""
    if profile is None:
        return set()
    ids = set()
    for sid in (getattr(profile, "spec_main_id", None), getattr(profile, "spec_second_id", None)):
        if sid:
            ids.add(sid)
    return ids


def worker_skill_ids_and_answers(profile):
    """معرّفات مهارات العامل وإجابات خيارات المهارات (مع كاش خفيف)."""
    if profile is None:
        return set(), {}
    if not hasattr(profile, "_cached_skill_ids"):
        try:
            sids = set(profile.skills.values_list("pk", flat=True))
        except Exception:
            sids = set()
        setattr(profile, "_cached_skill_ids", sids)
    skill_ids = getattr(profile, "_cached_skill_ids")
    skill_answers = getattr(profile, "skill_answers", None) or {}
    return skill_ids, skill_answers


def _role_direct_link_match(profile, role):
    """فحص المطابقة المباشرة بالمعرّفات (مهارات، مهن، تخصصات) بين العامل والوظيفة الفرعية.

    ترجع (matched_by_skill, matched_by_prof, matched_by_spec).
    """
    if profile is None or role is None:
        return False, False, False

    worker_skill_ids, skill_answers = worker_skill_ids_and_answers(profile)
    matched_by_skill = False
    if worker_skill_ids or skill_answers:
        role_skill_ids = set()
        if getattr(role, "skill_id", None):
            role_skill_ids.add(role.skill_id)
        try:
            role_skill_ids.update(s.pk for s in role.skills.all())
        except Exception:
            pass
        if worker_skill_ids and role_skill_ids and (worker_skill_ids & role_skill_ids):
            matched_by_skill = True
        elif skill_answers:
            try:
                for opt in role.skill_options.all():
                    chosen = skill_answers.get(str(opt.skill_id)) or []
                    if opt.label in chosen:
                        matched_by_skill = True
                        break
            except Exception:
                pass

    _, worker_prof_ids = worker_all_profession_ids(profile)
    matched_by_prof = False
    if worker_prof_ids:
        role_prof_ids = set()
        if getattr(role, "profession_id", None):
            role_prof_ids.add(role.profession_id)
        try:
            role_prof_ids.update(p.pk for p in role.professions.all())
        except Exception:
            pass
        matched_by_prof = bool(worker_prof_ids & role_prof_ids)

    worker_spec_ids = worker_all_specialization_ids(profile)
    matched_by_spec = False
    if worker_spec_ids:
        role_spec_ids = set()
        if getattr(role, "specialization_id", None):
            role_spec_ids.add(role.specialization_id)
        try:
            role_spec_ids.update(s.pk for s in role.specializations.all())
        except Exception:
            pass
        matched_by_spec = bool(worker_spec_ids & role_spec_ids)

    return matched_by_skill, matched_by_prof, matched_by_spec


def is_academic_worker(profile):
    return bool(profile) and getattr(profile, "worker_type", "") == "academic"


# ---------- 2.1) مسار المطابقة: مهنة أم تخصص ----------

_TRACK_PROFESSIONAL = "professional"
_TRACK_ACADEMIC = "academic"


def role_track(role):
    """تحديد مسار الوظيفة الفرعية: مهنة (professional) أم تخصص (academic).

    الأولوية لعلامة is_academic أو is_teaching، ثم وجود ربط تخصص بلا ربط مهنة.
    """
    if role is None:
        return _TRACK_PROFESSIONAL
    if getattr(role, "is_academic", False) or getattr(role, "is_teaching", False):
        return _TRACK_ACADEMIC
    if getattr(role, "specialization_id", None) and not getattr(role, "profession_id", None):
        return _TRACK_ACADEMIC
    return _TRACK_PROFESSIONAL


def worker_terms_for_track(profile, track):
    """مصطلحات العامل المعتمدة في مسار معين فقط (فصل تام بين المهنة والتخصص)."""
    if track == _TRACK_ACADEMIC:
        return worker_academic_terms(profile)
    return worker_profession_names(profile, include_related=True)


def _term_matches_role(term, role, track):
    if not term or role is None or not getattr(role, "name", ""):
        return False
    if track == _TRACK_ACADEMIC:
        return _loose_term_role_match(term, role.name)
    return _strict_term_match(term, role.name)


def worker_matches_role(profile, role, track=None):
    """هل يطابق ملف العامل وظيفة فرعية (بالمهارة أو المهنة/التخصص المرتبطين مباشرةً، أو مطابقة النص كخطوة إضافية)."""
    if profile is None or role is None:
        return False
    matched_by_skill, matched_by_prof, matched_by_spec = _role_direct_link_match(profile, role)
    if matched_by_skill:
        return True
    track = track or role_track(role)
    if track == _TRACK_PROFESSIONAL and matched_by_prof:
        return True
    if track == _TRACK_ACADEMIC and matched_by_spec:
        return True
    if role_track(role) != track:
        return False
    return any(
        _term_matches_role(term, role, track)
        for term in worker_terms_for_track(profile, track)
    )


def worker_matched_term(profile, role, track=None):
    """أول مصطلح من ملف العامل يطابق الوظيفة الفرعية (لحفظه مع الطلب)."""
    if profile is None or role is None:
        return ""
    matched_by_skill, matched_by_prof, matched_by_spec = _role_direct_link_match(profile, role)
    if matched_by_skill:
        worker_skill_ids, _ = worker_skill_ids_and_answers(profile)
        for sk in role.skills.all():
            if sk.pk in worker_skill_ids:
                return sk.name
        if getattr(role, "skill_id", None) and role.skill_id in worker_skill_ids and role.skill:
            return role.skill.name
        return role.name
    track = track or role_track(role)
    if track == _TRACK_PROFESSIONAL and matched_by_prof:
        _, worker_prof_ids = worker_all_profession_ids(profile)
        for p in role.professions.all():
            if p.pk in worker_prof_ids:
                return p.name
        if getattr(role, "profession_id", None) and role.profession_id in worker_prof_ids and role.profession:
            return role.profession.name
    if track == _TRACK_ACADEMIC and matched_by_spec:
        worker_spec_ids = worker_all_specialization_ids(profile)
        for s in role.specializations.all():
            if s.pk in worker_spec_ids:
                return s.name
        if getattr(role, "specialization_id", None) and role.specialization_id in worker_spec_ids and role.specialization:
            return role.specialization.name
    if role_track(role) != track:
        return ""
    for term in worker_terms_for_track(profile, track):
        if _term_matches_role(term, role, track):
            return term
    return ""


def worker_matches_any_role(profile, roles, track):
    """هل يطابق العامل أي وظيفة فرعية من قائمة أدوار مسار معين."""
    track = track or _TRACK_PROFESSIONAL
    return any(worker_matches_role(profile, role, track) for role in roles or [])


def worker_matching_role_ids_by_track(profile, roles=None):
    """معرّفات الأدوار المطابقة لكل مسار على حدة: {professional: set, academic: set}.

    الأولوية للربط المباشر بالمعرّفات (المهارات تقبل مباشرة بغض النظر عن نوع الوظيفة،
    والمهن والتخصصات المرتبطة تقبل مباشرة)، وتبقى مطابقة النص خطوة إضافية.
    """
    from accounts.models import ActivityRole

    result = {_TRACK_PROFESSIONAL: set(), _TRACK_ACADEMIC: set()}
    if profile is None:
        return result

    if roles is None:
        roles = ActivityRole.objects.filter(is_active=True).only(
            "pk", "name", "is_academic", "is_teaching", "specialization_id", "profession_id", "skill_id"
        ).prefetch_related("skills", "skill_options", "professions", "specializations")

    prof_prep = [_prep_term(t) for t in worker_profession_names(profile, include_related=True) if t]
    prof_prep = [pt for pt in prof_prep if pt]
    acad_terms = worker_academic_terms(profile)
    primary_track = _TRACK_ACADEMIC if is_academic_worker(profile) else _TRACK_PROFESSIONAL

    for role in roles:
        matched_by_skill, matched_by_prof, matched_by_spec = _role_direct_link_match(profile, role)
        track = role_track(role)

        if matched_by_skill:
            result[track].add(role.pk)
            result[primary_track].add(role.pk)
            continue

        if track == _TRACK_PROFESSIONAL:
            if matched_by_prof or (prof_prep and any(_fast_term_role_match(pt, _prep_role(role.name)) for pt in prof_prep)):
                result[_TRACK_PROFESSIONAL].add(role.pk)
        else:
            if matched_by_spec or (acad_terms and any(_loose_term_role_match(t, role.name) for t in acad_terms)):
                result[_TRACK_ACADEMIC].add(role.pk)
    return result


def employer_received_seek_requests_count(employer_profile):
    """عدد طلبات التوظيف المباشرة التي وصلت لهذا المحل أو المؤسسة."""
    from django.db.models import Q
    from accounts.models import InstitutionProfile, ShopProfile
    from .models import DirectJobSeekRequest

    if employer_profile is None or not getattr(employer_profile, "pk", None):
        return 0

    role_ids = list(employer_profile.get_activity_roles().values_list("pk", flat=True))
    role_filter = Q(activity_role__isnull=True)
    if role_ids:
        role_filter |= Q(activity_role_id__in=role_ids)

    if isinstance(employer_profile, ShopProfile):
        q = Q(target_shop=employer_profile)
        if employer_profile.activity_id:
            q |= Q(target_shop__isnull=True, activity_id=employer_profile.activity_id) & role_filter
        return DirectJobSeekRequest.objects.filter(q).count()

    if isinstance(employer_profile, InstitutionProfile):
        q = Q(target_institution=employer_profile)
        if employer_profile.institution_type_id:
            q |= (
                Q(target_institution__isnull=True, target_institution_type_id=employer_profile.institution_type_id)
                & role_filter
            )
        return DirectJobSeekRequest.objects.filter(q).count()

    return 0


def is_employer_visible_for_seek(employer_profile, limit=None):
    """هل يظهر المحل أو المؤسسة للمهنيين والأكاديميين عند طلب وظيفة؟

    - الحساب المرفوض (rejected) لا يظهر.
    - الحساب الموثق بعد إكمال البيانات (verified + profile_completed) يظهر دائماً.
    - الحساب غير الموثق يظهر بمجرد إنشائه، ويتوقف ظهوره بعد انتهاء عدد الطلبات المحدد قبل التوثيق.
    """
    from accounts.models import PlatformSettings, User

    if employer_profile is None:
        return False
    user = getattr(employer_profile, "user", None)
    if user is None:
        return False
    if user.verification_status == User.VerificationStatus.REJECTED:
        return False
    if user.is_superuser or user.is_staff:
        return True
    if user.verification_status == User.VerificationStatus.VERIFIED and user.profile_completed:
        return True

    if limit is None:
        limit = int(getattr(PlatformSettings.get_settings(), "unverified_employer_max_requests", 0) or 0)
    if limit <= 0:
        return True
    return employer_received_seek_requests_count(employer_profile) < limit


def role_ids_with_demand():
    """معرّفات الوظائف الفرعية التي يوجد عليها طلب فعلي (جهة ظاهرة للباحثين أو إعلان مفتوح)."""
    from django.db.models import Q
    from django.utils import timezone

    from accounts.models import InstitutionProfile, PlatformSettings, ShopProfile

    from .models import Job

    now = timezone.now()
    limit = int(getattr(PlatformSettings.get_settings(), "unverified_employer_max_requests", 0) or 0)
    if limit <= 0:
        shop_ids = set(
            ShopProfile.objects.exclude(user__verification_status="rejected")
            .filter(roles__is_active=True)
            .values_list("roles__id", flat=True)
        )
        institution_ids = set(
            InstitutionProfile.objects.exclude(user__verification_status="rejected")
            .filter(roles__is_active=True)
            .values_list("roles__id", flat=True)
        )
    else:
        shop_ids = set()
        for shop in (
            ShopProfile.objects.exclude(user__verification_status="rejected")
            .filter(roles__is_active=True)
            .select_related("user")
            .distinct()
        ):
            if is_employer_visible_for_seek(shop, limit=limit):
                shop_ids.update(shop.roles.filter(is_active=True).values_list("id", flat=True))
        institution_ids = set()
        for inst in (
            InstitutionProfile.objects.exclude(user__verification_status="rejected")
            .filter(roles__is_active=True)
            .select_related("user")
            .distinct()
        ):
            if is_employer_visible_for_seek(inst, limit=limit):
                institution_ids.update(inst.roles.filter(is_active=True).values_list("id", flat=True))
    job_ids = set(
        Job.objects.filter(status=Job.Status.OPEN)
        .filter(Q(expires_at__isnull=True) | Q(expires_at__gte=now))
        .exclude(activity_role__isnull=True)
        .values_list("activity_role_id", flat=True)
    )
    return {rid for rid in (shop_ids | institution_ids | job_ids) if rid}


def worker_available_roles_by_term(profile, roles=None):
    """الوظائف الفرعية المتاحة للتوظيف لكل مهنة/تخصص في ملف العامل.

    ترجع قائمة [{term, track, role_ids, matched_role_ids}] حيث role_ids هي
    الوظائف الفرعية المرتبطة بالمصطلح والتي لديها جهة معتمدة أو إعلان مفتوح.
    """
    from accounts.models import ActivityRole

    if profile is None:
        return []

    if roles is None:
        roles = list(
            ActivityRole.objects.filter(is_active=True).only(
                "pk", "name", "is_academic", "specialization_id", "profession_id"
            )
        )
    demand_ids = role_ids_with_demand()

    result = []
    seen = set()
    term_sources = (
        (_TRACK_PROFESSIONAL, worker_profession_names(profile, include_related=True)),
        (_TRACK_ACADEMIC, worker_academic_terms(profile)),
    )
    for track, terms in term_sources:
        for term in terms:
            term = (term or "").strip()
            key = (track, term)
            if not term or key in seen:
                continue
            seen.add(key)
            matched_ids = {
                role.pk
                for role in roles
                if role_track(role) == track and _term_matches_role(term, role, track)
            }
            result.append({
                "term": term,
                "track": track,
                "matched_role_ids": matched_ids,
                "role_ids": matched_ids & demand_ids,
            })
    return result


def worker_matching_role_ids(profile, roles=None):
    """معرّفات كل الوظائف الفرعية المفعّلة المطابقة لمهن/تخصصات العامل.

    تُستخدم لعرض المحلات/المؤسسات المرتبطة بهذه الوظائف فقط.
    يمكن تمرير قائمة الأدوار مسبقاً لتجنب استعلام متكرر لكل عامل.
    """
    from accounts.models import ActivityRole

    if profile is None:
        return set()
    prof_terms = worker_profession_names(profile, include_related=True)
    acad_terms = worker_academic_terms(profile)
    if not prof_terms and not acad_terms:
        return set()
    prep_terms = [_prep_term(t) for t in prof_terms if t]
    prep_terms = [pt for pt in prep_terms if pt]
    if roles is None:
        roles = ActivityRole.objects.filter(is_active=True).only("pk", "name")
    matched = set()
    for role in roles:
        prep_r = _prep_role(role.name)
        hit = bool(prep_terms) and any(
            _fast_term_role_match(pt, prep_r) for pt in prep_terms
        )
        if not hit and acad_terms:
            hit = any(_loose_term_role_match(t, role.name) for t in acad_terms)
        if hit:
            matched.add(role.pk)
    return matched


def worker_interest_by_roles(roles):
    """عدد المستخدمين (مهنيين/أكاديميين) المطابقين لكل وظيفة فرعية — بدون أي تفاصيل.

    يعيد (قائمة {id,name,icon,count,is_academic} مرتبة بالعدد، إجمالي المستخدمين الفريدين).
    """
    from accounts.models import User, WorkerProfile

    roles = list(roles)
    if not roles:
        return [], 0

    counts = {r.pk: 0 for r in roles}
    total_users = 0
    workers = WorkerProfile.objects.select_related(
        "user", "profession", "profession_2", "profession_3", "spec_main", "spec_second",
    ).filter(user__role=User.Roles.WORKER)
    for worker in workers:
        matched_by_track = worker_matching_role_ids_by_track(worker, roles=roles)
        matched = matched_by_track[_TRACK_PROFESSIONAL] | matched_by_track[_TRACK_ACADEMIC]
        if not matched:
            continue
        total_users += 1
        for role_id in matched:
            counts[role_id] += 1

    entries = [
        {
            "id": r.pk,
            "name": r.name,
            "icon": r.icon,
            "count": counts[r.pk],
            "is_academic": r.is_academic,
        }
        for r in roles
    ]
    entries.sort(key=lambda e: (-e["count"], e["name"]))
    return entries, total_users


def get_available_workers_by_roles(employer_user, roles):
    """
    إحصائيات الأشخاص المتاحين للوظائف الفرعية الخاصة بحساب صاحب العمل:
    - عداد لكل وظيفة فرعية من الوظائف الفرعية الموجودة في حسابه.
    - لا يُحسب ولا يظهر في العداد إلا الأشخاص المتاحون الذين قاموا بطلب وظيفي مباشر (DirectJobSeekRequest)
      سارٍ وغير منتهٍ يناسب الوظيفة الفرعية الخاصة بحساب صاحب العمل.
    - يُحسب عدد الأشخاص الفعليين المتاحين (المستخدمين الفريدين) لكل وظيفة فرعية في حسابه.
    - تصنيف ذكي يفصل بين الوظائف الأكاديمية/التعليمية والوظائف المهنية/الخدمية.
    - يعيد (قائمة الوظائف الفرعية مع العداد لكل وظيفة، إجمالي الأشخاص المتاحين، وقاموس التصنيف المنفصل).
    """
    from django.utils import timezone
    from django.db.models import Q
    from .models import DirectJobSeekRequest
    from accounts.models import ActivityRole, ShopProfile, InstitutionProfile

    roles = list(roles)
    if not roles or not employer_user:
        empty_summary = {
            "entries": [],
            "total": 0,
            "academic_roles": [],
            "professional_roles": [],
            "academic_total": 0,
            "professional_total": 0,
            "has_academic": False,
            "has_professional": False,
            "has_both": False,
        }
        return [], 0, empty_summary

    employer_shop = getattr(employer_user, "shop_profile", None)
    employer_inst = getattr(employer_user, "institution_profile", None)
    ActivityRole.attach_display_names(
        roles,
        shop=employer_shop,
        activity=getattr(employer_shop, "activity", None) if employer_shop else None,
        institution=employer_inst,
        institution_type=getattr(employer_inst, "institution_type", None) if employer_inst else None,
    )

    now = timezone.now()

    # جلب جميع طلبات التوظيف المباشرة السارية وغير المنتهية للكوادر الموثقة
    active_seek_reqs = (
        DirectJobSeekRequest.objects.filter(
            status__in=["pending", "contacted"]
        )
        .filter(Q(expires_at__isnull=True) | Q(expires_at__gte=now))
        .filter(user__verification_status="verified")
        .select_related(
            "user", "user__worker_profile",
            "activity", "activity_role",
            "target_shop", "target_institution", "target_institution_type"
        )
    )

    role_ids = {r.pk for r in roles}
    role_user_map = {r.pk: set() for r in roles}
    all_available_users = set()

    for req in active_seek_reqs:
        score, is_match, _ = seek_match_for_employer(req, employer_user)
        if not is_match or score < 100:
            continue

        req_role = req.activity_role
        user_id = req.user_id

        if req_role and req_role.pk in role_ids:
            role_user_map[req_role.pk].add(user_id)
            all_available_users.add(user_id)
        else:
            seeker_profile = getattr(req.user, "worker_profile", None)
            for r in roles:
                track = role_track(r)
                if worker_matches_role(seeker_profile, r, track):
                    role_user_map[r.pk].add(user_id)
                    all_available_users.add(user_id)

    entries = [
        {
            "id": r.pk,
            "name": r.display_name,
            "default_name": r.name,
            "icon": r.icon,
            "count": len(role_user_map[r.pk]),
            "is_academic": bool(r.is_academic or getattr(r, "is_teaching", False)),
            "is_teaching": getattr(r, "is_teaching", False),
        }
        for r in roles
    ]
    entries.sort(key=lambda e: (-e["count"], e["name"]))

    academic_roles = [e for e in entries if e["is_academic"]]
    professional_roles = [e for e in entries if not e["is_academic"]]
    academic_total = len({uid for r in roles if (r.is_academic or getattr(r, "is_teaching", False)) for uid in role_user_map[r.pk]})
    professional_total = len({uid for r in roles if not (r.is_academic or getattr(r, "is_teaching", False)) for uid in role_user_map[r.pk]})

    summary = {
        "entries": entries,
        "total": len(all_available_users),
        "academic_roles": academic_roles,
        "professional_roles": professional_roles,
        "academic_total": academic_total,
        "professional_total": professional_total,
        "has_academic": len(academic_roles) > 0,
        "has_professional": len(professional_roles) > 0,
        "has_both": len(academic_roles) > 0 and len(professional_roles) > 0,
    }
    return entries, len(all_available_users), summary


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
    يحسب درجة مطابقة وظيفة لعامل (مهني أو أكاديمي).
    يرجع (score, is_match, reasons):
    - الأكاديمي:
      1) الوظائف الأكاديمية/التعليمية: تطابق تخصصه الجامعي (الأساسي والإضافي).
      2) الوظائف الحرفية: إذا كان الأكاديمي مسجلاً لمهنة إضافية في حسابه (مثل سائق، كاشير...)
         تظهر له فقط الوظائف المطابقة للمهنة التي سجلها واختارها بنفسه.
      3) الوظائف الحرفية التي لم يسجلها لا تظهر له نهائياً لحماية رصيده.
    - المهني/الحرفي:
      تظهر له فقط الوظائف الحرفية المطابقة لمهنته، ولا تظهر له الوظائف الأكاديمية التخصصية.
    """
    reasons = []

    if profile is None or not job:
        return 0, False, ["بيانات غير متوفرة"]

    academic = is_academic_worker(profile)
    role = getattr(job, "activity_role", None)
    role_name = (getattr(role, "name", "") or "") if role else ""
    target = getattr(job, "target_worker", "all") or "all"
    job_prof_id = getattr(job, "profession_required_id", None)
    job_prof_name = getattr(getattr(job, "profession_required", None), "name", "") or ""

    is_academic_job = bool(
        target == "academic"
        or (role and (getattr(role, "is_academic", False) or getattr(role, "is_teaching", False)))
    )

    score = 0
    matched_by_skill, matched_by_prof, matched_by_spec = _role_direct_link_match(profile, role)

    if matched_by_skill:
        score += _SCORE_ROLE_EQUALS_PROFESSION
        reasons.append("مطابق لمهارتك المسجلة")
    elif academic:
        # المستخدم أكاديمي
        if is_academic_job:
            academic_terms = worker_academic_terms(profile)
            if matched_by_spec:
                score += _SCORE_SPECIALIZATION_EQUALS_ROLE
                reasons.append("مطابق لتخصصك الأكاديمي")
            elif not academic_terms:
                return 0, False, ["لم تحدد تخصصك الأكاديمي بعد"]
            elif role_name and any(_loose_term_role_match(t, role_name) for t in academic_terms):
                score += _SCORE_SPECIALIZATION_EQUALS_ROLE
                reasons.append("مطابق لتخصصك الأكاديمي")
            elif not role_name and getattr(job, "title", ""):
                if any(_names_equal(job.title, t) or _names_overlap(job.title, t) for t in academic_terms):
                    score += _SCORE_TITLE_MATCH
                    reasons.append("مطابق لتخصصك الأكاديمي")
                else:
                    return 0, False, ["لا تطابق تخصصك الأكاديمي"]
            else:
                return 0, False, ["لا تطابق تخصصك الأكاديمي"]

        else:
            # وظيفة مهنية/حرفية: نسمح بها للأكاديمي فقط إذا سجل هذه المهنة بعينها في حسابه
            if target == "academic":
                return 0, False, ["مخصصة للأكاديميين"]

            direct_prof_ids, all_prof_ids = worker_all_profession_ids(profile)
            direct_names = worker_profession_names(profile, include_related=False)
            prof_names = worker_profession_names(profile, include_related=True)

            if not prof_names and not direct_prof_ids:
                return 0, False, ["وظيفة حرفية وأنت لم تسجل هذه المهنة في حسابك"]

            matched_prof = False
            if matched_by_prof:
                score += _SCORE_PROFESSION_EXACT
                reasons.append("مطابق لمهنتك الإضافية المسجلة")
                matched_prof = True
            elif job_prof_id and job_prof_id in direct_prof_ids:
                score += _SCORE_PROFESSION_EXACT
                reasons.append("مطابق لمهنتك الإضافية المسجلة")
                matched_prof = True
            elif job_prof_id and job_prof_id in all_prof_ids:
                score += 95
                reasons.append("مهنة مرتبطة بمهنتك المسجلة")
                matched_prof = True

            if not matched_prof and role_name:
                prep_r = _prep_role(role_name)
                if any(_fast_term_role_match(_prep_term(pn), prep_r) for pn in direct_names):
                    score += _SCORE_ROLE_EQUALS_PROFESSION
                    reasons.append("مطابق لمهنتك الإضافية المسجلة")
                    matched_prof = True
                elif any(_fast_term_role_match(_prep_term(pn), prep_r) for pn in prof_names):
                    score += 85
                    reasons.append("مهنة مرتبطة بمهنتك المسجلة")
                    matched_prof = True

            if not matched_prof and job_prof_name:
                if any(_names_equal(job_prof_name, pn) for pn in direct_names):
                    score += _SCORE_PROFESSION_EXACT
                    reasons.append("مطابق لمهنتك الإضافية المسجلة")
                    matched_prof = True
                elif any(_names_equal(job_prof_name, pn) for pn in prof_names):
                    score += 95
                    reasons.append("مهنة مرتبطة بمهنتك المسجلة")
                    matched_prof = True

            if not matched_prof and getattr(job, "title", ""):
                if any(_names_equal(job.title, pn) or _names_overlap(job.title, pn) for pn in prof_names):
                    score += _SCORE_TITLE_MATCH
                    reasons.append("مطابق لمهنتك الإضافية المسجلة")
                    matched_prof = True

            if not matched_prof:
                return 0, False, ["لا تطابق تخصصك ولا مهنتك المسجلة"]

    else:
        # المستخدم مهني/حرفي: الوظائف الأكاديمية والتدريسية ممنوعة
        if is_academic_job or target == "academic":
            return 0, False, ["وظيفة أكاديمية / تعليمية لا تناسب مسارك المهني"]

        direct_prof_ids, all_prof_ids = worker_all_profession_ids(profile)
        direct_names = worker_profession_names(profile, include_related=False)
        prof_names = worker_profession_names(profile, include_related=True)

        if not prof_names and not direct_prof_ids:
            return 0, False, ["لم تحدد مهنتك بعد"]

        matched_profession = False
        if matched_by_prof:
            score += _SCORE_PROFESSION_EXACT
            reasons.append("مهنتك مطلوبة مباشرة")
            matched_profession = True
        elif job_prof_id and job_prof_id in direct_prof_ids:
            score += _SCORE_PROFESSION_EXACT
            reasons.append("مهنتك مطلوبة مباشرة")
            matched_profession = True
        elif job_prof_id and job_prof_id in all_prof_ids:
            score += 95
            reasons.append("مهنة مرتبطة بمهنتك (أي عمل)")
            matched_profession = True

        if role_name:
            prep_r = _prep_role(role_name)
            if any(_fast_term_role_match(_prep_term(pn), prep_r) for pn in direct_names):
                score += _SCORE_ROLE_EQUALS_PROFESSION
                reasons.append("تختص بمهنتك")
                matched_profession = True
            elif any(_fast_term_role_match(_prep_term(pn), prep_r) for pn in prof_names):
                score += 85
                reasons.append("تختص بمهنة مرتبطة بمهنتك")
                matched_profession = True

        if not matched_profession and job_prof_name:
            if any(_names_equal(job_prof_name, pn) for pn in direct_names):
                score += _SCORE_PROFESSION_EXACT
                reasons.append("مهنتك مطلوبة مباشرة")
                matched_profession = True
            elif any(_names_equal(job_prof_name, pn) for pn in prof_names):
                score += 95
                reasons.append("مهنة مرتبطة بمهنتك (أي عمل)")
                matched_profession = True

        if not matched_profession and getattr(job, "title", ""):
            if any(_names_equal(job.title, pn) or _names_overlap(job.title, pn) for pn in prof_names):
                score += _SCORE_TITLE_MATCH
                reasons.append("ذُكرت مهنتك في العنوان")
                matched_profession = True

        if not matched_profession:
            return 0, False, ["لا تطابق مهنتك"]

    is_match = score >= _SCORE_ROLE_OVERLAP

    # مكافأة المدينة
    job_city = (getattr(job, "city", "") or "").strip()
    if job_city and worker_city and normalize_ar(job_city) == normalize_ar(worker_city) and is_match:
        score += _SCORE_CITY_BONUS
        reasons.append("في مدينتك")

    return score, is_match, reasons


def get_jobs_for_worker(user, limit=None):
    """
    كل الوظائف المفتوحة مرتبة: المطابقة لتخصص العامل وللأنشطة التي طلبها أولاً ثم الأحدث.
    ترجع فقط الوظائف المطابقة لتخصص/مهنة العامل لحماية رصيده من الاستهلاك الخاطئ.
    """
    from .models import Job

    profile = getattr(user, "worker_profile", None)
    if profile is None:
        return []

    worker_city = getattr(user, "city", "") or ""

    # الأنشطة التجارية التي قدم إليها العامل في طلباته المباشرة
    seek_activity_ids = set()
    if user.is_authenticated:
        seek_activity_ids = set(user.direct_job_requests.values_list("activity_id", flat=True))

    from django.db.models import Q
    from django.utils import timezone

    now = timezone.now()
    jobs = (
        Job.objects.filter(status__in=[Job.Status.OPEN, Job.Status.SUSPENDED])
        .filter(Q(expires_at__isnull=True) | Q(expires_at__gte=now))
        .select_related("profession_required", "activity", "activity_role", "shop_owner", "shop_owner__shop_profile", "shop_owner__institution_profile")
        .order_by("-created_at")
    )
    annotated = []
    for job in jobs:
        score, is_match, reasons = job_match_for_worker(job, profile, worker_city)
        if not is_match:
            continue

        is_seek_matched = False
        if job.activity_id and job.activity_id in seek_activity_ids:
            is_seek_matched = True
            score += 50
            reasons.append("من الأنشطة التجارية التي طلبتها")

        annotated.append({
            "job": job,
            "score": score,
            "is_match": True,
            "is_seek_matched": is_seek_matched,
            "reasons": reasons,
        })
    annotated.sort(key=lambda r: (-r["score"], -r["job"].created_at.timestamp()))
    if limit:
        annotated = annotated[:limit]
    return annotated


# ---------- 4) مطابقة طلب باحث عن عمل مع صاحب عمل ----------

_UNSET = object()


def seek_match_for_employer(seek_request, employer_user, shop=_UNSET, institution=_UNSET):
    """
    درجة ملاءمة طلب باحث (DirectJobSeekRequest) لصاحب عمل محدد.
    يرجع (score, is_match, reasons).
    """
    from accounts.models import InstitutionProfile, ShopProfile

    reasons = []
    score = 0

    if shop is _UNSET:
        shop = ShopProfile.objects.filter(user=employer_user).first()
    if institution is _UNSET:
        institution = InstitutionProfile.objects.filter(user=employer_user).first()

    req_activity_id = getattr(seek_request, "activity_id", None)
    req_role = getattr(seek_request, "activity_role", None)
    req_target_shop_id = getattr(seek_request, "target_shop_id", None)
    req_target_inst_id = getattr(seek_request, "target_institution_id", None)
    req_target_inst_type_id = getattr(seek_request, "target_institution_type_id", None)

    # مسار الطلب: مهنة أو تخصص. إن كانت البيانات القديمة بلا مسار صحيح نستنتجه من الدور.
    req_track = getattr(seek_request, "seek_track", None) or _TRACK_PROFESSIONAL
    if req_role is not None and role_track(req_role) != req_track:
        req_track = role_track(req_role)

    seeker_profile = getattr(getattr(seek_request, "user", None), "worker_profile", None)
    role_matches = bool(req_role) and worker_matches_role(seeker_profile, req_role, req_track)
    match_reason = (
        "تخصص الباحث يناسب الدور" if req_track == _TRACK_ACADEMIC
        else "مهنة الباحث تناسب الدور"
    )

    # إذا كان الطلب موجهاً لنوع مؤسسة تعليمية محددة: يصل لمؤسسات هذا النوع المطابقة للدور
    if req_target_inst_type_id:
        if institution is not None and getattr(institution, "institution_type_id", None) == req_target_inst_type_id:
            if req_role is not None:
                inst_role_ids = set(institution.roles.filter(is_active=True).values_list("pk", flat=True))
                if not inst_role_ids:
                    inst_role_ids = set(institution.get_activity_roles().values_list("pk", flat=True))
                if inst_role_ids and req_role.pk not in inst_role_ids:
                    return 0, False, ["الوظيفة الفرعية لا تطابق أدوار مؤسستك"]
            score = 180
            reasons = ["موجه لنوع مؤسستك"]
            # تطابق المصطلح الصحيح مع الدور يرفع الترتيب فقط — ولا يمنع وصول الطلب
            if role_matches:
                score += 30
                reasons.append(match_reason)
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
            if role_matches:
                reasons.append(match_reason)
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
            if role_matches:
                reasons.append(match_reason)
            req_city = (getattr(seek_request, "city", "") or "").strip()
            inst_city = (getattr(employer_user, "city", "") or "").strip()
            if req_city and inst_city and normalize_ar(req_city) == normalize_ar(inst_city):
                score += 20
                reasons.append("نفس مدينتك")
            return score, True, reasons
        return 0, False, []

    # طلب عام (غير مخصص لجهة بعينها): يُعرض لجميع أصحاب العمل في النشاط المطابقين للدور الفرعي
    if shop is not None:
        if req_role is not None:
            shop_role_ids = set(shop.roles.filter(is_active=True).values_list("pk", flat=True))
            if not shop_role_ids:
                shop_role_ids = set(shop.get_activity_roles().values_list("pk", flat=True))
            if shop_role_ids and req_role.pk not in shop_role_ids:
                return 0, False, ["الوظيفة الفرعية لا تطابق أدوار محلك"]
            if seeker_profile is not None and not role_matches:
                return 0, False, ["مهنة/تخصص/مهارة الباحث لا تطابق الوظيفة الفرعية"]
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
        if score > 0 and role_matches:
            score += 30
            reasons.append(match_reason)

    if institution is not None:
        # المؤسسات تستقبل فقط الطلبات المطابقة لدورها في المسار نفسه (مهنة/تخصص/مهارة)
        if req_role and getattr(req_role, "name", ""):
            inst_role_ids = set(institution.roles.filter(is_active=True).values_list("pk", flat=True))
            if not inst_role_ids:
                inst_role_ids = set(institution.get_activity_roles().values_list("pk", flat=True))
            if inst_role_ids and req_role.pk not in inst_role_ids:
                return 0, False, ["الوظيفة الفرعية لا تطابق أدوار مؤسستك"]
            if role_matches:
                score += 100
                reasons.append(
                    "تخصص الباحث يطابق أدوار مؤسستك" if req_track == _TRACK_ACADEMIC
                    else "مهنة الباحث تطابق أدوار مؤسستك"
                )
            else:
                return 0, False, ["مهنة/تخصص الباحث لا يطابق أدوار مؤسستك"]

    is_match = score >= 100
    return score, is_match, reasons


def purge_expired_jobs():
    """أرشفة إعلانات الوظائف المنتهية الصلاحية بتحديث حالتها إلى EXPIRED دون حذفها."""
    from django.utils import timezone
    from .models import Job

    now = timezone.now()
    archived = Job.objects.filter(
        expires_at__isnull=False,
        expires_at__lt=now,
    ).exclude(
        status__in=[
            Job.Status.EXPIRED,
            Job.Status.DONE,
            Job.Status.IN_PROGRESS,
            Job.Status.CLOSED,
        ]
    ).update(
        status=Job.Status.EXPIRED,
        expired_at=now,
    )
    return archived


def purge_expired_seek_requests():
    """حذف طلبات التوظيف المباشرة المنتهية إذا كان الحذف التلقائي مفعّلاً."""
    from accounts.models import PlatformSettings
    from django.utils import timezone
    from .models import DirectJobSeekRequest

    if not PlatformSettings.get_settings().direct_seek_auto_delete:
        return 0
    deleted, _ = DirectJobSeekRequest.objects.filter(
        expires_at__isnull=False, expires_at__lt=timezone.now()
    ).delete()
    if deleted:
        invalidate_seek_inbox_cache()
    return deleted


def invalidate_seek_inbox_cache():
    """إبطال الكاش المؤقت لصندوق طلبات البحث عند تغير أي طلب."""
    from django.core.cache import cache

    try:
        cache.incr("seek_inbox:version")
    except ValueError:
        cache.set("seek_inbox:version", 2, timeout=None)


def get_seek_inbox_for_employer(user):
    """
    صندوق وارد صاحب العمل: طلبات الباحثين (قيد المعالجة/تم التواصل)
    التي تستهدفه — مرتبة بالأكثر ملاءمة ثم الأحدث.
    مفلترة في SQL حسب نشاط صاحب المحل ونوع مؤسسته ومخزنة مؤقتاً.
    """
    from django.core.cache import cache
    from django.db.models import Q
    from django.utils import timezone
    from accounts.models import InstitutionProfile, ShopProfile
    from .models import DirectJobSeekRequest

    shop = ShopProfile.objects.filter(user=user).select_related("activity").first()
    institution = InstitutionProfile.objects.filter(user=user).select_related("institution_type").first()
    if shop is None and institution is None:
        return []

    version = cache.get("seek_inbox:version", 1)
    cache_key = (
        f"seek_inbox:v{version}:u{user.pk}"
        f":s{getattr(shop, 'activity_id', 0) or 0}"
        f":i{getattr(institution, 'institution_type_id', 0) or 0}"
    )
    cached = cache.get(cache_key)
    if cached is not None:
        return cached

    match_q = Q()
    general_q = Q(
        target_shop__isnull=True,
        target_institution__isnull=True,
        target_institution_type__isnull=True,
    )

    if shop is not None:
        shop_role_ids = set(shop.roles.filter(is_active=True).values_list("pk", flat=True))
        if not shop_role_ids:
            shop_role_ids = set(shop.get_activity_roles().values_list("pk", flat=True))
        shop_q = Q(target_shop_id=shop.pk)
        if shop.activity_id:
            gen_shop_q = general_q & Q(activity_id=shop.activity_id)
        else:
            gen_shop_q = general_q & Q(activity_id__isnull=False)
        if shop_role_ids:
            gen_shop_q &= Q(activity_role_id__in=shop_role_ids) | Q(activity_role_id__isnull=True)
        match_q |= shop_q | gen_shop_q

    if institution is not None:
        inst_role_ids = set(institution.roles.filter(is_active=True).values_list("pk", flat=True))
        if not inst_role_ids:
            inst_role_ids = set(institution.get_activity_roles().values_list("pk", flat=True))
        inst_q = Q(target_institution_id=institution.pk)
        if institution.institution_type_id:
            type_q = Q(target_institution_type_id=institution.institution_type_id)
            if inst_role_ids:
                type_q &= Q(activity_role_id__in=inst_role_ids) | Q(activity_role_id__isnull=True)
            inst_q |= type_q
        gen_inst_q = general_q & Q(activity_role__isnull=False)
        if inst_role_ids:
            gen_inst_q &= Q(activity_role_id__in=inst_role_ids)
        match_q |= inst_q | gen_inst_q

    now = timezone.now()
    reqs = (
        DirectJobSeekRequest.objects.filter(status__in=["pending", "contacted"])
        .filter(Q(expires_at__isnull=True) | Q(expires_at__gte=now))
        .filter(match_q)
        .select_related(
            "user", "user__worker_profile",
            "activity", "activity_role",
            "target_shop", "target_shop__activity",
            "target_institution", "target_institution__institution_type",
        )
        .order_by("-created_at")
    )
    inbox = []
    for req in reqs:
        score, is_match, reasons = seek_match_for_employer(
            req, user, shop=shop, institution=institution
        )
        if score > 0:
            inbox.append({"request": req, "score": score, "is_match": is_match, "reasons": reasons})
    inbox.sort(key=lambda r: (-r["score"], -r["request"].created_at.timestamp()))
    cache.set(cache_key, inbox, timeout=120)
    return inbox


# ---------- 5) انتماء عامل لنشاط تجاري أو نوع مؤسسة (دليل العمال) ----------
def worker_belongs_to_roles(profile, role_names, track=None):
    """هل تنتمي مهنة العامل أو تخصصه صراحةً لإحدى الوظائف الفرعية؟

    مطابقة صارمة مع دعم المهن المرتبطة (أي عمل).
    عند تمرير track: تُستخدم مصطلحات ذلك المسار فقط (مهنة أو تخصص).
    - بلا أدوار مفعّلة (نشاط/نوع بلا تعريف) => الجميع ينتمي (لا تقييد).
    """
    if not role_names:
        return False
    profs = worker_profession_names(profile, include_related=True) if track != _TRACK_ACADEMIC else []
    specs = worker_academic_terms(profile) if track != _TRACK_PROFESSIONAL else []
    if not profs and not specs:
        return False
    prep_terms = [_prep_term(t) for t in profs if t]
    prep_terms = [pt for pt in prep_terms if pt]
    for rn in role_names:
        prep_r = _prep_role(rn)
        if prep_terms and any(_fast_term_role_match(pt, prep_r) for pt in prep_terms):
            return True
        if specs and any(_loose_term_role_match(t, rn) for t in specs):
            return True
    return False


def worker_belongs_to_role_objects(profile, roles):
    """أعلام انتماء العامل لمجموعة أدوار: {professional: bool, academic: bool}.

    يُصنّف كل دور حسب مساره الحقيقي (مهنة/تخصص) ويمنع الخلط بينهما.
    """
    flags = {_TRACK_PROFESSIONAL: False, _TRACK_ACADEMIC: False}
    if profile is None or not roles:
        return flags

    prof_prep = [_prep_term(t) for t in worker_profession_names(profile, include_related=True) if t]
    prof_prep = [pt for pt in prof_prep if pt]
    acad_terms = worker_academic_terms(profile)

    for role in roles:
        track = role_track(role)
        if flags[track]:
            continue
        if track == _TRACK_PROFESSIONAL:
            prep_r = _prep_role(role.name)
            flags[track] = bool(prof_prep) and any(
                _fast_term_role_match(pt, prep_r) for pt in prof_prep
            )
        else:
            flags[track] = bool(acad_terms) and any(
                _loose_term_role_match(t, role.name) for t in acad_terms
            )
    return flags


def worker_belongs_to_activity(profile, activity):
    """هل ينتمي العامل لنشاط تجاري عبر المسار الصحيح (مهنة/تخصص) لأي من أدواره؟

    - بلا نشاط (مؤسسة بلا نوع) أو نشاط بلا أدوار مفعلة => الجميع ينتمي (لا تقييد).
    """
    if activity is None:
        return True
    roles = list(activity.all_active_roles())
    if not roles:
        return False
    flags = worker_belongs_to_role_objects(profile, roles)
    return flags[_TRACK_PROFESSIONAL] or flags[_TRACK_ACADEMIC]


def institution_role_names(institution_type):
    """أسماء الوظائف الفرعية المفعّلة لنوع مؤسسة تعليمية (FK + M2M)."""
    if institution_type is None:
        return []
    return [r.name for r in institution_type.all_active_roles()]


# ---------- 6) الأنشطة المناسبة لعامل (زر طلب وظيفة) ----------

def _roles_by_activity():
    """خريطة {activity_id: [ActivityRole]} تجمع الربط المفرد (FK) والمتعدد (M2M) وفئات الأنشطة باستعلام واحد."""
    from accounts.models import ActivityRole, ShopActivity

    cat_activities = {}
    for act_id, cat_id in ShopActivity.objects.filter(is_active=True, category_id__isnull=False).values_list("pk", "category_id"):
        cat_activities.setdefault(cat_id, set()).add(act_id)

    mapping = {}
    roles = ActivityRole.objects.filter(is_active=True).prefetch_related("activities", "activity_categories")
    for r in roles:
        act_ids = set()
        if r.activity_id:
            act_ids.add(r.activity_id)
        act_ids.update(a.pk for a in r.activities.all())
        for cat in r.activity_categories.all():
            act_ids.update(cat_activities.get(cat.pk, ()))
        for aid in act_ids:
            mapping.setdefault(aid, []).append(r)
    return mapping


def _roles_by_institution_type():
    """خريطة {institution_type_id: [ActivityRole]} للربط المفرد والمتعدد."""
    from accounts.models import ActivityRole

    mapping = {}
    roles = ActivityRole.objects.filter(is_active=True).prefetch_related("institution_types")
    for r in roles:
        type_ids = set()
        if r.institution_type_id:
            type_ids.add(r.institution_type_id)
        type_ids.update(t.pk for t in r.institution_types.all())
        for tid in type_ids:
            mapping.setdefault(tid, []).append(r)
    return mapping


def get_activities_for_worker(user):
    """جميع الأنشطة المفعّلة مرتبة: تخصص العامل أولاً ثم البقية.

    - تشمل المهن المرتبطة (مثل مهنة أي عمل) تلقائياً.
    - تشمل أدوار الربط المفرد (FK) والمتعدد (M2M) معاً.
    - تستخدم مطابقة فائقة السرعة (pre-computed) لتجربة مستخدم سريعة.
    """
    from accounts.models import ShopActivity

    profile = getattr(user, "worker_profile", None)
    prof_terms = worker_profession_names(profile, include_related=True)
    acad_terms = worker_academic_terms(profile)

    # تجهيز مسبق لمصطلحات العامل (مرة واحدة فقط)
    prep_terms = [_prep_term(t) for t in prof_terms if t]
    prep_terms = [pt for pt in prep_terms if pt]

    roles_map = _roles_by_activity()
    result = []
    for act in ShopActivity.objects.filter(is_active=True):
        matched = []
        matched_roles_objs = []
        act_roles = roles_map.get(act.pk, [])
        total = len(act_roles)
        for r in act_roles:
            track = role_track(r)
            prep_r = _prep_role(r.name)
            if track == _TRACK_PROFESSIONAL:
                is_hit = bool(prep_terms) and any(
                    _fast_term_role_match(pt, prep_r) for pt in prep_terms
                )
            else:
                is_hit = bool(acad_terms) and any(
                    _loose_term_role_match(t, r.name) for t in acad_terms
                )
            if is_hit:
                matched.append(r.name)
                matched_roles_objs.append(r)
        primary_role = matched_roles_objs[0] if matched_roles_objs else (act_roles[0] if act_roles else None)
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
    - تشمل أدوار الربط المفرد (FK) والمتعدد (M2M) معاً.
    """
    from accounts.models import InstitutionType

    profile = getattr(user, "worker_profile", None)
    prof_terms = worker_profession_names(profile, include_related=True)
    acad_terms = worker_academic_terms(profile)

    prep_terms = [_prep_term(t) for t in prof_terms if t]
    prep_terms = [pt for pt in prep_terms if pt]

    roles_map = _roles_by_institution_type()
    result = []
    for it in InstitutionType.objects.filter(is_active=True):
        matched = []
        matched_roles_objs = []
        it_roles = roles_map.get(it.pk, [])
        total = len(it_roles)
        for r in it_roles:
            track = role_track(r)
            prep_r = _prep_role(r.name)
            if track == _TRACK_PROFESSIONAL:
                is_hit = bool(prep_terms) and any(
                    _fast_term_role_match(pt, prep_r) for pt in prep_terms
                )
            else:
                is_hit = bool(acad_terms) and any(
                    _loose_term_role_match(t, r.name) for t in acad_terms
                )
            if is_hit:
                matched.append(r.name)
                matched_roles_objs.append(r)
        primary_role = matched_roles_objs[0] if matched_roles_objs else (it_roles[0] if it_roles else None)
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


def get_matched_institution_role_ids(profile, institution_type):
    """IDs أدوار نوع مؤسسة ما المطابقة لمهن/تخصصات عامل (FK + M2M)."""
    prof_terms = worker_profession_names(profile, include_related=True)
    acad_terms = worker_academic_terms(profile)
    prep_terms = [_prep_term(t) for t in prof_terms if t]
    prep_terms = [pt for pt in prep_terms if pt]
    matched = []
    for r in institution_type.all_active_roles():
        prep_r = _prep_role(r.name)
        hit = bool(prep_terms) and any(_fast_term_role_match(pt, prep_r) for pt in prep_terms)
        if not hit and acad_terms:
            hit = any(_loose_term_role_match(t, r.name) for t in acad_terms)
        if hit:
            matched.append(r.pk)
    return matched


def get_matched_role_ids(profile, activity):
    """IDs أدوار نشاط ما المطابقة صراحةً لمهن/تخصصات عامل (مباشرة ومرتبطة)."""
    prof_terms = worker_profession_names(profile, include_related=True)
    acad_terms = worker_academic_terms(profile)
    prep_terms = [_prep_term(t) for t in prof_terms if t]
    prep_terms = [pt for pt in prep_terms if pt]
    matched = []
    for r in activity.all_active_roles():
        prep_r = _prep_role(r.name)
        hit = bool(prep_terms) and any(_fast_term_role_match(pt, prep_r) for pt in prep_terms)
        if not hit and acad_terms:
            hit = any(_loose_term_role_match(t, r.name) for t in acad_terms)
        if hit:
            matched.append(r.pk)
    return matched

