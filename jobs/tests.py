from django.test import TestCase, Client, override_settings
from django.urls import reverse
from accounts.models import (
    User,
    WorkerProfile,
    InstitutionProfile,
    InstitutionType,
    ActivityRole,
    ShopActivity,
    ShopProfile,
    Profession,
)
from jobs.models import Job, DirectJobSeekRequest


@override_settings(
    STORAGES={
        "default": {"BACKEND": "django.core.files.storage.FileSystemStorage"},
        "staticfiles": {"BACKEND": "django.contrib.staticfiles.storage.StaticFilesStorage"},
    }
)
class SeekGroupingAndDisplayTests(TestCase):
    def setUp(self):
        # 1. إنشاء عامل (مهني / حارس)
        self.worker_user = User.objects.create_user(
            username="worker1",
            phone="777000001",
            password="password123",
            full_name="علي الحارس",
            role=User.Roles.WORKER,
            verification_status="verified",
            city="صنعاء",
        )
        self.profession = Profession.objects.create(name="حارس")
        self.worker_profile = WorkerProfile.objects.create(
            user=self.worker_user,
            profession=self.profession,
        )

        # 2. إنشاء نوع مؤسسة: مدرسة
        self.school_type = InstitutionType.objects.create(name="مدرسة", icon="🏫")
        self.role_guard = ActivityRole.objects.create(
            name="حارس",
            institution_type=self.school_type,
            profession=self.profession,
            is_active=True,
        )
        self.role_security = ActivityRole.objects.create(
            name="حارس أمن ليلي",
            institution_type=self.school_type,
            profession=self.profession,
            is_active=True,
        )

        # 3. مدرستان تحتاجان حارس (2 مدرسات)
        self.school_user1 = User.objects.create_user(
            username="school1",
            phone="777000002",
            password="password123",
            full_name="مدرسة النور",
            role=User.Roles.INSTITUTION,
            verification_status="verified",
            city="صنعاء",
        )
        self.inst1 = InstitutionProfile.objects.create(
            user=self.school_user1,
            institution_name="مدرسة النور الأهلية",
            institution_type=self.school_type,
        )
        self.inst1.roles.add(self.role_guard)
        Job.objects.create(
            shop_owner=self.school_user1,
            title="مطلوب حارس أمن",
            activity_role=self.role_guard,
            city="صنعاء",
        )

        self.school_user2 = User.objects.create_user(
            username="school2",
            phone="777000003",
            password="password123",
            full_name="مدرسة الأمل",
            role=User.Roles.INSTITUTION,
            verification_status="verified",
            city="صنعاء",
        )
        self.inst2 = InstitutionProfile.objects.create(
            user=self.school_user2,
            institution_name="مدرسة الأمل الحديثة",
            institution_type=self.school_type,
        )
        self.inst2.roles.add(self.role_guard)
        self.inst2.roles.add(self.role_security)
        Job.objects.create(
            shop_owner=self.school_user2,
            title="حارس مدرسة",
            activity_role=self.role_guard,
            city="صنعاء",
        )

        # 4. محل تجاري (سوبرماركت) يحتاج حارس
        self.shop_activity = ShopActivity.objects.create(name="سوبرماركت", icon="🏪")
        self.shop_role_guard = ActivityRole.objects.create(
            name="حارس أمن",
            activity=self.shop_activity,
            profession=self.profession,
            is_active=True,
        )
        self.shop_user = User.objects.create_user(
            username="shop1",
            phone="777000004",
            password="password123",
            full_name="سوبرماركت الخير",
            role=User.Roles.SHOP_OWNER,
            verification_status="verified",
            city="صنعاء",
        )
        self.shop1 = ShopProfile.objects.create(
            user=self.shop_user,
            shop_name="سوبرماركت الخير التجاري",
            activity=self.shop_activity,
        )
        self.shop1.roles.add(self.shop_role_guard)
        Job.objects.create(
            shop_owner=self.shop_user,
            title="مطلوب حارس للمحل",
            activity_role=self.shop_role_guard,
            city="صنعاء",
        )

        self.client = Client()
        self.client.force_login(self.worker_user)

    def test_seek_step1_shows_one_card_per_entity_even_with_multiple_roles(self):
        """التحقق من ظهور بطاقة واحدة لكل فئة وجهة حتى عند وجود وظيفتين فرعيتين بنفس الجهة ومدرستين."""
        url = reverse("jobs:seek_step1")
        response = self.client.get(url)
        self.assertEqual(response.status_code, 200)

        institution_cards = response.context["institution_cards"]
        shop_cards = response.context["shop_cards"]

        # بطاقة واحدة فقط لمدرسة (رغم وجود مدرستين ووظيفتين فرعيتين)
        self.assertEqual(len(institution_cards), 1)
        inst_card = institution_cards[0]
        self.assertEqual(inst_card["label"], "مدرسة")
        self.assertEqual(inst_card["employers_count"], 2)
        # تشمل الوظائف الفرعية المطلوبة
        self.assertIn("حارس", inst_card["role_names"])

        # بطاقة واحدة فقط للسوبرماركت
        self.assertEqual(len(shop_cards), 1)
        shop_card = shop_cards[0]
        self.assertEqual(shop_card["label"], "سوبرماركت")
        self.assertEqual(shop_card["employers_count"], 1)

    def test_seek_submit_and_my_seek_requests_grouped_display(self):
        """التحقق من تقديم الطلب وظهوره في شاشة طلباتي بشكل مختصر موحد بدون تكرار."""
        submit_url = reverse("jobs:seek_submit")
        post_data = {
            "track": "professional",
            "city": "صنعاء",
            # تقديم لمدرسة وسوبرماركت
            "institution_type_role_pairs": [f"{self.school_type.pk}:{self.role_guard.pk}"],
            "activity_role_pairs": [f"{self.shop_activity.pk}:{self.shop_role_guard.pk}"],
        }
        res_submit = self.client.post(submit_url, post_data, follow=True)
        self.assertEqual(res_submit.status_code, 200)

        # التحقق من شاشة طلباتي
        reqs_url = reverse("jobs:my_seek_requests")
        response = self.client.get(reqs_url)
        self.assertEqual(response.status_code, 200)

        seek_cards = response.context["seek_cards"]
        # يجب أن تكون بطاقة واحدة فقط موحدة للمهنة: حارس (بدون بطاقات منفصلة لكل طلب)
        self.assertEqual(len(seek_cards), 1)
        card = seek_cards[0]
        self.assertEqual(card["term"], "حارس")
        self.assertEqual(card["track_label"], "مهنة")
        # وصل الطلب إلى: 2 مؤسسات (مدرستين) + 1 محل (سوبرماركت) = 3 جهات إجمالاً
        self.assertEqual(card["institutions_count"], 2)
        self.assertEqual(card["shops_count"], 1)
        self.assertEqual(card["total_recipients"], 3)

        # التحقق من النص المعروض في القالب
        content = response.content.decode("utf-8")
        self.assertIn("تم وصول طلبك إلى عدد", content)
        self.assertIn("3", content)
        self.assertIn("محل تجاري", content)
        self.assertIn("مؤسستين تعليميتين", content)
        self.assertIn("حارس", content)


class SkillAndCategoryMatchingTests(TestCase):
    """اختبارات مطابقة المهارات والربط المباشر والربط بفئات الأنشطة والمؤسسات المتعددة."""

    def setUp(self):
        from accounts.models import ShopActivityCategory, Skill, Specialization

        self.spec = Specialization.objects.create(name="رياضيات", is_active=True, code="spec_math")
        self.skill = Skill.objects.create(name="إدارة الصف التفاعلي", is_active=True)

        self.academic_user = User.objects.create_user(
            username="acad_teacher",
            phone="777100001",
            password="password123",
            full_name="أستاذ رياضيات",
            role=User.Roles.WORKER,
            verification_status="verified",
            city="صنعاء",
        )
        self.acad_profile = WorkerProfile.objects.create(
            user=self.academic_user,
            worker_type=WorkerProfile.WorkerType.ACADEMIC,
            spec_main=self.spec,
        )
        self.acad_profile.skills.add(self.skill)

        # مدرسة مرتبطة بنوع مؤسسة فقط (بدون ربط يدوي للوظيفة في inst.roles)
        self.school_type = InstitutionType.objects.create(name="مدرسة أهلية", icon="🏫")
        self.school_user = User.objects.create_user(
            username="school_cat",
            phone="777100002",
            password="password123",
            full_name="مدرسة النور",
            role=User.Roles.INSTITUTION,
            verification_status="verified",
            city="صنعاء",
        )
        self.school = InstitutionProfile.objects.create(
            user=self.school_user,
            institution_name="مدرسة النور الأهلية",
            institution_type=self.school_type,
        )

        # وظيفة فرعية اسمها لا يطابق نص التخصص ("رياضيات")، لكنها مربوطة بالمهارة وبنوع المؤسسة
        self.teaching_role = ActivityRole.objects.create(
            name="تدريس ثانوي وابتدائي واعدادي",
            institution_type=self.school_type,
            is_academic=True,
            is_teaching=True,
            is_active=True,
        )
        self.teaching_role.skills.add(self.skill)

        # فئة نشاط تجاري ومحل مسجل تحت نشاط ضمن هذه الفئة
        self.category = ShopActivityCategory.objects.create(name="فئة التعليم والخدمات")
        self.activity = ShopActivity.objects.create(name="مركز تدريبي", category=self.category)
        self.shop_user = User.objects.create_user(
            username="shop_cat",
            phone="777100003",
            password="password123",
            full_name="مركز الأفق",
            role=User.Roles.SHOP_OWNER,
            verification_status="verified",
            city="صنعاء",
        )
        self.shop = ShopProfile.objects.create(
            user=self.shop_user,
            shop_name="مركز الأفق التدريبي",
            activity=self.activity,
        )

        # وظيفة فرعية مربوطة بالفئة كاملة فقط (بدون FK مفرد) ومربوطة بالمهارة
        self.category_role = ActivityRole(
            name="مدرب مهارات",
            is_active=True,
        )
        self.category_role.full_clean()  # لا يتطلب نشاطاً مفرداً أو نوع مؤسسة مفرداً
        self.category_role.save()
        self.category_role.activity_categories.add(self.category)
        self.category_role.skills.add(self.skill)

        self.client = Client()
        self.client.force_login(self.academic_user)

    def test_skill_match_shows_school_and_category_shop_in_seek_step1(self):
        """المهارة المرتبطة بوظيفة تقبل مباشرة وتظهر المدرسة والمحل التابع للفئة في شاشة طلب وظيفة."""
        response = self.client.get(reverse("jobs:seek_step1"))
        self.assertEqual(response.status_code, 200)

        inst_cards = response.context["institution_cards"]
        shop_cards = response.context["shop_cards"]

        self.assertEqual(len(inst_cards), 1)
        self.assertEqual(inst_cards[0]["label"], "مدرسة أهلية")
        self.assertIn("تدريس ثانوي وابتدائي واعدادي", inst_cards[0]["role_names"])

        self.assertEqual(len(shop_cards), 1)
        self.assertEqual(shop_cards[0]["label"], "مركز تدريبي")
        self.assertIn("مدرب مهارات", shop_cards[0]["role_names"])

    def test_shop_inherits_category_roles(self):
        """أي محل مسجل ضمن فئة محددة يأخذ جميع الوظائف الفرعية التابعة للفئة."""
        roles = list(self.shop.get_activity_roles())
        self.assertIn(self.category_role, roles)

    def test_submit_seek_request_with_skill_matched_role(self):
        """تقديم طلب وظيفة على وظيفة متطابقة بالمهارة ينجح بدون اشتراط تطابق النص."""
        res = self.client.post(
            reverse("jobs:seek_submit"),
            {
                "track": "academic",
                "city": "صنعاء",
                "institution_type_role_pairs": [f"{self.school_type.pk}:{self.teaching_role.pk}"],
                "activity_role_pairs": [f"{self.activity.pk}:{self.category_role.pk}"],
            },
            follow=True,
        )
        self.assertEqual(res.status_code, 200)
        from jobs.models import DirectJobSeekRequest

        self.assertEqual(DirectJobSeekRequest.objects.filter(user=self.academic_user).count(), 2)

    def test_browse_category_and_institution_type_counters(self):
        """التحقق من ظهور العداد في شاشة فئة النشاط التجاري وشاشة نوع المؤسسة التعليمية."""
        # ربط الوظيفة الفرعية مباشرة بمحلات ومؤسسات إضافية
        self.category_role.institutions.add(self.school)
        self.teaching_role.shops.add(self.shop)

        res_cat = self.client.get(reverse("jobs:browse_activity_category", args=[self.category.pk]))
        self.assertEqual(res_cat.status_code, 200)
        cat_roles = {item["role"].pk: item for item in res_cat.context["roles_data"]}
        self.assertIn(self.category_role.pk, cat_roles)
        self.assertEqual(cat_roles[self.category_role.pk]["shops_count"], 1)
        self.assertEqual(cat_roles[self.category_role.pk]["institutions_count"], 1)
        self.assertEqual(cat_roles[self.category_role.pk]["total_employers"], 2)

        res_inst = self.client.get(reverse("jobs:browse_institution_type", args=[self.school_type.pk]))
        self.assertEqual(res_inst.status_code, 200)
        inst_roles = {item["role"].pk: item for item in res_inst.context["roles_data"]}
        self.assertIn(self.teaching_role.pk, inst_roles)
        self.assertEqual(inst_roles[self.teaching_role.pk]["shops_count"], 1)
        self.assertEqual(inst_roles[self.teaching_role.pk]["institutions_count"], 1)
        self.assertEqual(inst_roles[self.teaching_role.pk]["total_employers"], 2)


class ExpiredJobAutoDeleteTests(TestCase):
    def setUp(self):
        self.shop_owner = User.objects.create_user(
            username="shop_expire_test",
            phone="770000111",
            password="pass",
            role=User.Roles.SHOP_OWNER,
            verification_status="verified",
        )
        self.client = Client()
        self.client.force_login(self.shop_owner)

    def test_expired_job_is_deleted_immediately(self):
        from datetime import timedelta
        from django.utils import timezone
        from jobs.models import Job

        now = timezone.now()
        expired_job = Job.objects.create(
            shop_owner=self.shop_owner,
            title="وظيفة منتهية",
            city="صنعاء",
            expires_at=now - timedelta(minutes=5),
        )
        active_job = Job.objects.create(
            shop_owner=self.shop_owner,
            title="وظيفة سارية",
            city="صنعاء",
            expires_at=now + timedelta(days=5),
        )
        permanent_job = Job.objects.create(
            shop_owner=self.shop_owner,
            title="وظيفة دائمة",
            city="صنعاء",
            expires_at=None,
        )

        res = self.client.get(reverse("jobs:job_list"))
        self.assertEqual(res.status_code, 200)
        self.assertFalse(Job.objects.filter(pk=expired_job.pk).exists())
        self.assertTrue(Job.objects.filter(pk=active_job.pk).exists())
        self.assertTrue(Job.objects.filter(pk=permanent_job.pk).exists())


class UnverifiedEmployerSeekVisibilityTests(TestCase):
    def setUp(self):
        from accounts.models import PlatformSettings, Specialization

        self.settings_obj = PlatformSettings.get_settings()
        self.settings_obj.free_mode_enabled = True
        self.settings_obj.unverified_employer_max_requests = 1
        self.settings_obj.save()

        self.prof = Profession.objects.create(name="كهربائي")
        self.spec = Specialization.objects.create(name="رياضيات")

        self.pro_user = User.objects.create_user(
            username="pro_worker_vis",
            phone="778100001",
            password="pass",
            full_name="مهني باحث",
            role=User.Roles.WORKER,
            verification_status="verified",
            profile_completed=True,
            city="صنعاء",
        )
        WorkerProfile.objects.create(
            user=self.pro_user,
            worker_type=WorkerProfile.WorkerType.PROFESSIONAL,
            profession=self.prof,
        )

        self.acad_user = User.objects.create_user(
            username="acad_worker_vis",
            phone="778100002",
            password="pass",
            full_name="أكاديمي باحث",
            role=User.Roles.WORKER,
            verification_status="verified",
            profile_completed=True,
            city="صنعاء",
        )
        WorkerProfile.objects.create(
            user=self.acad_user,
            worker_type=WorkerProfile.WorkerType.ACADEMIC,
            spec_main=self.spec,
        )

        self.activity = ShopActivity.objects.create(name="ورشة كهرباء", is_active=True)
        self.shop_role = ActivityRole.objects.create(
            name="فني كهرباء",
            activity=self.activity,
            profession=self.prof,
            is_active=True,
        )
        self.shop_user = User.objects.create_user(
            username="unverified_shop_1",
            phone="778100003",
            password="pass",
            full_name="صاحب محل غير موثق",
            role=User.Roles.SHOP_OWNER,
            verification_status=User.VerificationStatus.PENDING,
            profile_completed=False,
            city="صنعاء",
        )
        self.shop = ShopProfile.objects.create(
            user=self.shop_user,
            shop_name="محل النور للكهرباء",
            activity=self.activity,
        )
        self.shop.roles.add(self.shop_role)

        self.inst_type = InstitutionType.objects.create(name="معهد لغات", is_active=True)
        self.inst_role = ActivityRole.objects.create(
            name="مدرس رياضيات",
            institution_type=self.inst_type,
            specialization=self.spec,
            is_academic=True,
            is_active=True,
        )
        self.inst_user = User.objects.create_user(
            username="unverified_inst_1",
            phone="778100004",
            password="pass",
            full_name="مدير معهد غير موثق",
            role=User.Roles.INSTITUTION,
            verification_status=User.VerificationStatus.PENDING,
            profile_completed=False,
            city="صنعاء",
        )
        self.inst = InstitutionProfile.objects.create(
            user=self.inst_user,
            institution_name="معهد الأفق",
            institution_type=self.inst_type,
        )
        self.inst.roles.add(self.inst_role)

    def test_unverified_shop_and_institution_appear_until_limit_then_hide_until_verified(self):
        from jobs.services import is_employer_visible_for_seek

        # 1. بمجرد إنشاء الحساب (غير موثق): يظهر للمهني والأكاديمي
        self.assertTrue(is_employer_visible_for_seek(self.shop))
        self.assertTrue(is_employer_visible_for_seek(self.inst))

        self.client.force_login(self.pro_user)
        resp_pro = self.client.get(reverse("jobs:seek_step1"))
        self.assertEqual(resp_pro.status_code, 200)
        self.assertContains(resp_pro, "ورشة كهرباء")

        api_resp = self.client.get(reverse("jobs:api_get_shops", args=[self.activity.pk]))
        self.assertEqual(api_resp.status_code, 200)
        self.assertEqual(len(api_resp.json()), 1)

        self.client.force_login(self.acad_user)
        resp_acad = self.client.get(reverse("jobs:seek_step1"))
        self.assertEqual(resp_acad.status_code, 200)
        self.assertContains(resp_acad, "معهد لغات")

        # 2. بعد وصول الطلب المحدد (1 طلب) قبل التوثيق: يتوقف ظهورهما
        DirectJobSeekRequest.objects.create(
            user=self.pro_user,
            activity=self.activity,
            activity_role=self.shop_role,
            target_shop=self.shop,
            seek_track="professional",
        )
        DirectJobSeekRequest.objects.create(
            user=self.acad_user,
            target_institution=self.inst,
            target_institution_type=self.inst_type,
            activity_role=self.inst_role,
            seek_track="academic",
        )
        self.assertFalse(is_employer_visible_for_seek(self.shop))
        self.assertFalse(is_employer_visible_for_seek(self.inst))

        self.client.force_login(self.pro_user)
        resp_pro_after = self.client.get(reverse("jobs:seek_step1"))
        self.assertNotContains(resp_pro_after, "ورشة كهرباء")
        api_resp_after = self.client.get(reverse("jobs:api_get_shops", args=[self.activity.pk]))
        self.assertEqual(len(api_resp_after.json()), 0)

        # 3. بعد توثيق الحساب وإكمال البيانات من الإدارة: يعود للظهور
        self.shop_user.profile_completed = True
        self.shop_user.save(update_fields=["profile_completed"])
        self.shop_user.mark_verified()
        self.assertTrue(is_employer_visible_for_seek(self.shop))

        resp_pro_verified = self.client.get(reverse("jobs:seek_step1"))
        self.assertContains(resp_pro_verified, "ورشة كهرباء")


class JobPermissionsAndPreProfileTests(TestCase):
    def setUp(self):
        from accounts.models import (
            ActivityRole,
            InstitutionProfile,
            InstitutionType,
            PlatformSettings,
            Profession,
            ShopActivity,
            ShopProfile,
            WorkerProfile,
        )

        self.ps = PlatformSettings.get_settings()
        self.ps.free_mode_enabled = False
        self.ps.complete_profile_after_job_posts = 1
        self.ps.complete_profile_after_profile_opens = 1
        self.ps.complete_profile_after_job_requests = 1
        self.ps.complete_profile_after_job_opens = 1
        self.ps.save()

        self.prof = Profession.objects.create(name="نجار اختبار", is_active=True)
        self.activity = ShopActivity.objects.create(name="نجارة اختبار", is_active=True)
        self.role = ActivityRole.objects.create(
            name="نجار", activity=self.activity, profession=self.prof, is_active=True
        )
        self.inst_type = InstitutionType.objects.create(name="مدرسة اختبار", is_active=True)
        self.inst_role = ActivityRole.objects.create(
            name="معلم اختبار", institution_type=self.inst_type, is_academic=True, is_active=True
        )

        self.shop1 = User.objects.create_user(
            username="779100001", phone="779100001", password="pass",
            full_name="محل 1", role=User.Roles.SHOP_OWNER,
            verification_status=User.VerificationStatus.PENDING, profile_completed=False,
        )
        ShopProfile.objects.create(user=self.shop1, shop_name="محل 1", activity=self.activity)

        self.shop2 = User.objects.create_user(
            username="779100002", phone="779100002", password="pass",
            full_name="محل 2", role=User.Roles.SHOP_OWNER,
            verification_status=User.VerificationStatus.VERIFIED, profile_completed=True,
        )
        ShopProfile.objects.create(user=self.shop2, shop_name="محل 2", activity=self.activity)

        self.inst1 = User.objects.create_user(
            username="779100003", phone="779100003", password="pass",
            full_name="مؤسسة 1", role=User.Roles.INSTITUTION,
            verification_status=User.VerificationStatus.PENDING, profile_completed=False,
        )
        InstitutionProfile.objects.create(user=self.inst1, institution_name="مؤسسة 1", institution_type=self.inst_type)

        self.worker1 = User.objects.create_user(
            username="779100004", phone="779100004", password="pass",
            full_name="عامل 1", role=User.Roles.WORKER,
            verification_status=User.VerificationStatus.PENDING, profile_completed=False,
        )
        WorkerProfile.objects.create(user=self.worker1, worker_type=WorkerProfile.WorkerType.PROFESSIONAL, profession=self.prof)

        self.worker2 = User.objects.create_user(
            username="779100005", phone="779100005", password="pass",
            full_name="عامل 2", role=User.Roles.WORKER,
            verification_status=User.VerificationStatus.VERIFIED, profile_completed=True,
        )
        WorkerProfile.objects.create(user=self.worker2, worker_type=WorkerProfile.WorkerType.PROFESSIONAL, profession=self.prof)

    def test_only_creator_employer_can_create_edit_and_delete_job(self):
        # العامل لا يمكنه إنشاء وظيفة
        self.client.force_login(self.worker2)
        resp_worker = self.client.get(reverse("jobs:job_create"))
        self.assertRedirects(resp_worker, reverse("accounts:dashboard"), fetch_redirect_response=False)

        # صاحب المحل 1 ينشئ وظيفة بمجرد إنشاء حسابه (قبل إكمال البيانات)
        self.client.force_login(self.shop1)
        resp_create = self.client.post(
            reverse("jobs:job_create"),
            {
                "title": "مطلوب نجار",
                "activity_role": self.role.pk,
                "shift_one_from": "08:00",
                "shift_one_to": "16:00",
                "description": "خبرة",
            },
        )
        self.assertRedirects(resp_create, reverse("jobs:job_list"), fetch_redirect_response=False)
        job = Job.objects.get(shop_owner=self.shop1)

        # بعد نفاذ الحد (1) يُطلب منه إكمال بياناته
        resp_create2 = self.client.get(reverse("jobs:job_create"))
        self.assertRedirects(resp_create2, reverse("accounts:complete_profile"), fetch_redirect_response=False)

        # صاحب المحل 2 لا يمكنه تعديل أو حذف وظيفة صاحب المحل 1
        self.client.force_login(self.shop2)
        resp_other_edit = self.client.post(reverse("jobs:job_edit", args=[job.pk]), {"title": "تعديل غير مصرح"})
        self.assertRedirects(resp_other_edit, reverse("jobs:job_detail", args=[job.pk]), fetch_redirect_response=False)
        job.refresh_from_db()
        self.assertEqual(job.title, "مطلوب نجار")

        resp_other_del = self.client.post(reverse("jobs:job_delete", args=[job.pk]))
        self.assertRedirects(resp_other_del, reverse("jobs:job_detail", args=[job.pk]), fetch_redirect_response=False)
        self.assertTrue(Job.objects.filter(pk=job.pk).exists())

        # صاحب المحل 1 (المنشئ) فقط يمكنه تعديل وحذف وظيفته
        self.client.force_login(self.shop1)
        resp_own_edit = self.client.post(
            reverse("jobs:job_edit", args=[job.pk]),
            {
                "title": "مطلوب نجار محترف",
                "activity_role": self.role.pk,
                "shift_one_from": "09:00",
                "shift_one_to": "17:00",
                "description": "خبرة محدثة",
            },
        )
        self.assertRedirects(resp_own_edit, reverse("jobs:job_detail", args=[job.pk]), fetch_redirect_response=False)
        job.refresh_from_db()
        self.assertEqual(job.title, "مطلوب نجار محترف")

        resp_own_del = self.client.post(reverse("jobs:job_delete", args=[job.pk]))
        self.assertRedirects(resp_own_del, reverse("jobs:job_list"), fetch_redirect_response=False)
        self.assertFalse(Job.objects.filter(pk=job.pk).exists())

    def test_pre_profile_limits_for_employer_profile_open_and_worker_job_open_apply(self):
        # صاحب المحل يفتح ملف عامل 1 (مسموح 1) ثم يُطلب إكمال البيانات عند ملف عامل 2
        self.client.force_login(self.shop1)
        r1 = self.client.get(reverse("accounts:profile_detail", args=[self.worker1.username]))
        self.assertEqual(r1.status_code, 200)
        r2 = self.client.get(reverse("accounts:profile_detail", args=[self.worker2.username]))
        self.assertRedirects(r2, reverse("accounts:complete_profile"), fetch_redirect_response=False)

        # العامل 1 يفتح وظيفة 1 ويقدم عليها ثم يُطلب إكمال البيانات عند وظيفة 2
        j1 = Job.objects.create(shop_owner=self.shop2, title="وظيفة 1", activity=self.activity, activity_role=self.role)
        j2 = Job.objects.create(shop_owner=self.shop2, title="وظيفة 2", activity=self.activity, activity_role=self.role)
        self.client.force_login(self.worker1)
        rj1 = self.client.get(reverse("jobs:job_detail", args=[j1.pk]))
        self.assertEqual(rj1.status_code, 200)
        ra1 = self.client.post(reverse("jobs:job_apply", args=[j1.pk]), {"message": "أرغب بالعمل"})
        self.assertRedirects(ra1, reverse("jobs:my_applications"), fetch_redirect_response=False)
        rj2 = self.client.get(reverse("jobs:job_detail", args=[j2.pk]))
        self.assertRedirects(rj2, reverse("accounts:complete_profile"), fetch_redirect_response=False)
