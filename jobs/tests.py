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

        from django.core.management import call_command

        res = self.client.get(reverse("jobs:job_list"))
        self.assertEqual(res.status_code, 200)
        # لا يتم حذف أو أرشفة الوظيفة أثناء الطلب العادي
        self.assertTrue(Job.objects.filter(pk=expired_job.pk).exists())
        expired_job.refresh_from_db()
        self.assertEqual(expired_job.status, Job.Status.OPEN)

        # بعد تشغيل أمر التطهير اليومي تُؤرشف الوظيفة المنتهية دون حذفها
        call_command("purge_expired")
        expired_job.refresh_from_db()
        self.assertEqual(expired_job.status, Job.Status.EXPIRED)
        self.assertIsNotNone(expired_job.expired_at)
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
        from datetime import timedelta
        from django.utils import timezone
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
        self.assertTrue(Job.objects.filter(pk=job.pk).exists())
        job.refresh_from_db()
        self.assertEqual(job.status, Job.Status.EXPIRED)
        self.assertIsNotNone(job.expired_at)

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


class NotificationAndAccessLockTests(TestCase):
    def setUp(self):
        from datetime import timedelta
        from django.utils import timezone
        from accounts.models import (
            ActivityRole,
            InstitutionProfile,
            InstitutionType,
            PlatformSettings,
            Profession,
            ShopActivity,
            ShopProfile,
            Skill,
            Specialization,
            SubscriptionPlan,
            UserSubscription,
            WorkerProfile,
        )

        self.ps = PlatformSettings.get_settings()
        self.ps.free_mode_enabled = False
        self.ps.complete_profile_after_job_opens = 1
        self.ps.complete_profile_after_profile_opens = 1
        self.ps.save()

        self.prof_match = Profession.objects.create(name="نجار موبيليا", is_active=True)
        self.prof_other = Profession.objects.create(name="سباك", is_active=True)
        self.spec_match = Specialization.objects.create(name="فيزياء", is_active=True)
        self.skill_match = Skill.objects.create(name="تقطيع خشب", is_active=True)

        self.activity = ShopActivity.objects.create(name="ورشة نجارة", is_active=True)
        self.role_carpenter = ActivityRole.objects.create(
            name="نجار", activity=self.activity, profession=self.prof_match, skill=self.skill_match, is_active=True
        )
        self.role_plumber = ActivityRole.objects.create(
            name="سباك", activity=self.activity, profession=self.prof_other, is_active=True
        )
        self.inst_type = InstitutionType.objects.create(name="مدرسة ثانوية", is_active=True)
        self.role_teacher = ActivityRole.objects.create(
            name="معلم فيزياء",
            institution_type=self.inst_type,
            specialization=self.spec_match,
            is_academic=True,
            is_teaching=True,
            is_active=True,
        )

        self.shop_owner = User.objects.create_user(
            username="778100001", phone="778100001", password="pass",
            full_name="صاحب ورشة", role=User.Roles.SHOP_OWNER, city="صنعاء",
            verification_status=User.VerificationStatus.VERIFIED, profile_completed=True,
        )
        self.shop_profile = ShopProfile.objects.create(
            user=self.shop_owner, shop_name="ورشة الأمل", activity=self.activity
        )
        self.shop_profile.roles.add(self.role_carpenter)

        self.other_shop_owner = User.objects.create_user(
            username="778100002", phone="778100002", password="pass",
            full_name="صاحب ورشة 2", role=User.Roles.SHOP_OWNER, city="صنعاء",
            verification_status=User.VerificationStatus.VERIFIED, profile_completed=True,
        )
        self.other_shop_profile = ShopProfile.objects.create(
            user=self.other_shop_owner, shop_name="ورشة السباكة", activity=self.activity
        )
        self.other_shop_profile.roles.add(self.role_plumber)

        self.inst_owner = User.objects.create_user(
            username="778100003", phone="778100003", password="pass",
            full_name="مدير مدرسة", role=User.Roles.INSTITUTION, city="صنعاء",
            verification_status=User.VerificationStatus.VERIFIED, profile_completed=True,
        )
        self.inst_profile = InstitutionProfile.objects.create(
            user=self.inst_owner, institution_name="مدرسة النجاح", institution_type=self.inst_type
        )
        self.inst_profile.roles.add(self.role_teacher)

        self.worker_prof = User.objects.create_user(
            username="778200001", phone="778200001", password="pass",
            full_name="أحمد النجار", role=User.Roles.WORKER, city="صنعاء",
            verification_status=User.VerificationStatus.VERIFIED, profile_completed=True,
            free_jobs_quota=0, free_seek_quota=0,
        )
        WorkerProfile.objects.create(
            user=self.worker_prof, worker_type=WorkerProfile.WorkerType.PROFESSIONAL, profession=self.prof_match
        )

        self.worker_skill = User.objects.create_user(
            username="778200002", phone="778200002", password="pass",
            full_name="خالد الماهر", role=User.Roles.WORKER, city="عدن",
            verification_status=User.VerificationStatus.VERIFIED, profile_completed=True,
            free_jobs_quota=0, free_seek_quota=0,
        )
        wp_skill = WorkerProfile.objects.create(
            user=self.worker_skill, worker_type=WorkerProfile.WorkerType.PROFESSIONAL
        )
        wp_skill.skills.add(self.skill_match)

        self.worker_other = User.objects.create_user(
            username="778200003", phone="778200003", password="pass",
            full_name="سالم السباك", role=User.Roles.WORKER, city="صنعاء",
            verification_status=User.VerificationStatus.VERIFIED, profile_completed=True,
            free_jobs_quota=0, free_seek_quota=0,
        )
        WorkerProfile.objects.create(
            user=self.worker_other, worker_type=WorkerProfile.WorkerType.PROFESSIONAL, profession=self.prof_other
        )

        self.worker_acad = User.objects.create_user(
            username="778200004", phone="778200004", password="pass",
            full_name="د. سارة", role=User.Roles.WORKER, city="صنعاء",
            verification_status=User.VerificationStatus.VERIFIED, profile_completed=True,
            free_jobs_quota=0, free_seek_quota=0,
        )
        WorkerProfile.objects.create(
            user=self.worker_acad, worker_type=WorkerProfile.WorkerType.ACADEMIC, spec_main=self.spec_match
        )

        self.worker_plan = SubscriptionPlan.objects.create(
            name="باقة كوادر", target_role=SubscriptionPlan.TargetRole.WORKER, duration_days=30, price=100, is_active=True
        )
        self.employer_plan = SubscriptionPlan.objects.create(
            name="باقة منشآت", target_role=SubscriptionPlan.TargetRole.EMPLOYER, duration_days=30, price=200, is_active=True
        )
        self.UserSubscription = UserSubscription

    def tearDown(self):
        from django.core.cache import cache
        cache.clear()

    def test_job_notifications_precheck_by_profession_skill_and_paid_mode_title_only(self):
        from accounts.models import NotificationRecipient
        from accounts.services.notifications import notify_matching_workers_for_job

        job = Job.objects.create(
            shop_owner=self.shop_owner,
            title="مطلوب نجار محترف",
            activity=self.activity,
            activity_role=self.role_carpenter,
            profession_required=self.prof_match,
            target_worker=Job.TargetWorker.PROFESSIONAL,
            description="تفاصيل سرية للراتب والمكان",
            salary_offer=5000,
        )
        count = notify_matching_workers_for_job(job)
        self.assertEqual(count, 2)  # worker_prof + worker_skill

        self.assertTrue(NotificationRecipient.objects.filter(user=self.worker_prof).exists())
        self.assertTrue(NotificationRecipient.objects.filter(user=self.worker_skill).exists())
        self.assertFalse(NotificationRecipient.objects.filter(user=self.worker_other).exists())
        self.assertFalse(NotificationRecipient.objects.filter(user=self.worker_acad).exists())

        # غير المشترك في الوضع المدفوع يصل له رابط الباقات والعنوان فقط بدون تفاصيل
        rec = NotificationRecipient.objects.get(user=self.worker_prof)
        self.assertIn(reverse("jobs:subscription_plans"), rec.notification.link)
        self.assertNotIn("تفاصيل سرية", rec.notification.message)

    def test_seek_notifications_precheck_employer_roles_and_hide_details_for_unsubscribed(self):
        from accounts.models import NotificationRecipient
        from accounts.services.notifications import notify_matching_employers_for_seek_request
        from jobs.models import DirectJobSeekRequest

        seek = DirectJobSeekRequest.objects.create(
            user=self.worker_prof,
            activity=self.activity,
            activity_role=self.role_carpenter,
            seek_track="professional",
            city="صنعاء",
        )
        count = notify_matching_employers_for_seek_request(seek)
        # فقط الورشة التي لديها دور النجار تستلم الإشعار (وليس ورشة السباكة أو المدرسة)
        self.assertEqual(count, 1)
        rec = NotificationRecipient.objects.get(user=self.shop_owner)
        # صاحب المحل غير مشترك في الوضع المدفوع => لا يظهر اسم العامل ولا مدينته في الإشعار
        self.assertNotIn("أحمد النجار", rec.notification.message)
        self.assertNotIn("صنعاء", rec.notification.message)
        self.assertIn(reverse("jobs:subscription_plans"), rec.notification.link)

    def test_free_mode_verification_limit_locks_ui_and_api(self):
        from rest_framework.test import APIClient

        self.ps.free_mode_enabled = True
        self.ps.save()

        unverified_worker = User.objects.create_user(
            username="778200099", phone="778200099", password="pass",
            full_name="عامل غير موثق", role=User.Roles.WORKER, city="صنعاء",
            verification_status=User.VerificationStatus.PENDING, profile_completed=False,
        )
        WorkerProfile.objects.create(
            user=unverified_worker, worker_type=WorkerProfile.WorkerType.PROFESSIONAL, profession=self.prof_match
        )
        j1 = Job.objects.create(
            shop_owner=self.shop_owner, title="نجار أبواب", activity=self.activity,
            activity_role=self.role_carpenter, profession_required=self.prof_match,
            description="وصف خاص", salary_offer=4000,
        )
        j2 = Job.objects.create(
            shop_owner=self.shop_owner, title="نجار نوافذ", activity=self.activity,
            activity_role=self.role_carpenter, profession_required=self.prof_match,
            description="وصف سري جداً", salary_offer=6000,
        )

        # قبل استهلاك الحد المفتوح: الـ API يعرض التفاصيل
        api_client = APIClient()
        api_client.force_authenticate(user=unverified_worker)
        resp_before = api_client.get(f"/jobs/api/jobs/{j1.pk}/")
        self.assertEqual(resp_before.status_code, 200)
        self.assertFalse(resp_before.data.get("is_locked"))
        self.assertEqual(resp_before.data.get("description"), "وصف خاص")

        # بعد استهلاك الحد المفتوح (1 وظيفة): يُحجب j2 في الـ API والواجهة حتى في الوضع المجاني!
        resp_after = api_client.get(f"/jobs/api/jobs/{j2.pk}/")
        self.assertEqual(resp_after.status_code, 200)
        self.assertTrue(resp_after.data.get("is_locked"))
        self.assertEqual(resp_after.data.get("lock_reason"), "verification_required")
        self.assertNotIn("description", resp_after.data)
        self.assertNotIn("salary_offer", resp_after.data)

        self.client.force_login(unverified_worker)
        list_resp = self.client.get(reverse("jobs:job_list"))
        self.assertContains(list_resp, "تم إيقاف عرض التفاصيل حتى التوثيق")
        self.assertNotContains(list_resp, "وصف سري جداً")

    def test_paid_mode_shop_and_worker_api_and_seek_inbox_locking(self):
        from rest_framework.test import APIClient
        from jobs.models import DirectJobSeekRequest

        self.ps.free_mode_enabled = False
        self.ps.save()

        DirectJobSeekRequest.objects.create(
            user=self.worker_prof,
            activity=self.activity,
            activity_role=self.role_carpenter,
            seek_track="professional",
            city="صنعاء",
            notes="خبرة 10 سنوات",
        )

        # صاحب محل غير مشترك في الوضع المدفوع: يرى العنوان فقط في seek_inbox و API الكوادر
        self.client.force_login(self.shop_owner)
        inbox_resp = self.client.get(reverse("jobs:seek_inbox"))
        self.assertEqual(inbox_resp.status_code, 200)
        self.assertContains(inbox_resp, "التفاصيل مقفلة")
        self.assertNotContains(inbox_resp, "أحمد النجار")
        self.assertNotContains(inbox_resp, "خبرة 10 سنوات")

        api_client = APIClient()
        api_client.force_authenticate(user=self.shop_owner)
        workers_api = api_client.get("/accounts/api/workers/")
        self.assertEqual(workers_api.status_code, 200)
        self.assertTrue(workers_api.data["results"][0]["is_locked"])
        self.assertEqual(workers_api.data["results"][0]["lock_reason"], "subscription_required")
        self.assertNotIn("user", workers_api.data["results"][0])

        # بعد الاشتراك: تظهر التفاصيل كاملة
        from datetime import timedelta
        from django.utils import timezone
        self.UserSubscription.objects.create(
            user=self.shop_owner,
            plan=self.employer_plan,
            start_date=timezone.now(),
            end_date=timezone.now() + timedelta(days=30),
            status=self.UserSubscription.Status.ACTIVE,
            is_paid=True,
        )
        inbox_sub_resp = self.client.get(reverse("jobs:seek_inbox"))
        self.assertContains(inbox_sub_resp, "أحمد النجار")
        self.assertContains(inbox_sub_resp, "خبرة 10 سنوات")

        workers_api_sub = api_client.get("/accounts/api/workers/")
        self.assertEqual(workers_api_sub.status_code, 200)
        self.assertIn("user", workers_api_sub.data["results"][0])

    def test_seek_submit_notifies_all_rows_and_close_allowed_for_unsubscribed(self):
        from accounts.models import NotificationRecipient
        from jobs.models import DirectJobSeekRequest

        self.ps.free_mode_enabled = True
        self.ps.save()

        # عامل لديه مهنة النجار + التخصص الأكاديمي (أو مهنة إضافية)
        multi_worker = User.objects.create_user(
            username="778200088", phone="778200088", password="pass",
            full_name="كادر متعدد", role=User.Roles.WORKER, city="صنعاء",
            verification_status=User.VerificationStatus.VERIFIED, profile_completed=True,
        )
        from accounts.models import WorkerProfile
        WorkerProfile.objects.create(
            user=multi_worker,
            worker_type=WorkerProfile.WorkerType.PROFESSIONAL,
            profession=self.prof_match,
            profession_2=self.prof_other,
        )

        self.client.force_login(multi_worker)
        resp = self.client.post(
            reverse("jobs:seek_submit"),
            {
                "track": "professional",
                "city": "صنعاء",
                "activity_role_pairs": [
                    f"{self.activity.pk}:{self.role_carpenter.pk}",
                    f"{self.activity.pk}:{self.role_plumber.pk}",
                ],
            },
            follow=False,
        )
        self.assertEqual(resp.status_code, 302)
        self.assertEqual(DirectJobSeekRequest.objects.filter(user=multi_worker).count(), 2)
        # يجب أن يصل الإشعار لكلا المحلين (ورشة الأمل للنجار + ورشة السباكة للسباك)
        self.assertTrue(NotificationRecipient.objects.filter(user=self.shop_owner).exists())
        self.assertTrue(NotificationRecipient.objects.filter(user=self.other_shop_owner).exists())

        # في الوضع المدفوع: غير المشترك يمكنه إغلاق الطلب (close) لكن لا يمكنه التواصل (contact)
        self.ps.free_mode_enabled = False
        self.ps.save()
        req = DirectJobSeekRequest.objects.filter(user=multi_worker, activity_role=self.role_carpenter).first()
        self.client.force_login(self.shop_owner)
        self.assertEqual(self.client.get(reverse("jobs:seek_decision", args=[req.pk, "contact"])).status_code, 405)
        resp_contact = self.client.post(reverse("jobs:seek_decision", args=[req.pk, "contact"]))
        self.assertRedirects(resp_contact, reverse("jobs:subscription_plans"), fetch_redirect_response=False)
        resp_close = self.client.post(reverse("jobs:seek_decision", args=[req.pk, "close"]))
        self.assertRedirects(resp_close, reverse("jobs:seek_inbox"), fetch_redirect_response=False)
        req.refresh_from_db()
        self.assertEqual(req.status, DirectJobSeekRequest.Status.CLOSED)

    def test_pending_verification_user_can_view_details_but_action_is_blocked(self):
        self.ps.free_mode_enabled = True
        self.ps.save()

        pending_worker = User.objects.create_user(
            username="778200077", phone="778200077", password="pass",
            full_name="عامل بانتظار التوثيق", role=User.Roles.WORKER, city="صنعاء",
            verification_status=User.VerificationStatus.PENDING, profile_completed=True,
        )
        from accounts.models import WorkerProfile
        WorkerProfile.objects.create(
            user=pending_worker, worker_type=WorkerProfile.WorkerType.PROFESSIONAL, profession=self.prof_match
        )
        job = Job.objects.create(
            shop_owner=self.shop_owner, title="نجار أثاث", activity=self.activity,
            activity_role=self.role_carpenter, profession_required=self.prof_match,
            description="تفاصيل الوظيفة الظاهرة للمراجعة", salary_offer=5000,
        )

        self.client.force_login(pending_worker)
        detail_resp = self.client.get(reverse("jobs:job_detail", args=[job.pk]))
        self.assertEqual(detail_resp.status_code, 200)
        # يرى التفاصيل ولا يُمنع من الرؤية، ولكن التقديم محجوب
        self.assertTrue(detail_resp.context["full_access"])
        self.assertFalse(detail_resp.context["can_apply"])
        self.assertContains(detail_resp, "تفاصيل الوظيفة الظاهرة للمراجعة")

        apply_resp = self.client.post(reverse("jobs:job_apply", args=[job.pk]), {"message": "تقديم"})
        self.assertRedirects(apply_resp, reverse("accounts:dashboard"), fetch_redirect_response=False)


class BatchABSecurityAndArchivalTests(TestCase):
    """اختبارات شاملة للدفعة أ (منع التغيير عبر GET + صلاحيات) والدفعة ب (الأرشفة بدل الحذف)."""

    def setUp(self):
        from datetime import timedelta
        from django.utils import timezone
        from accounts.models import (
            ActivityRole,
            PlatformSettings,
            Profession,
            ShopActivity,
            ShopProfile,
            SubscriptionPlan,
            UserSubscription,
            WorkerProfile,
        )

        self.ps = PlatformSettings.get_settings()
        self.ps.free_mode_enabled = False
        self.ps.save()

        self.activity, _ = ShopActivity.objects.get_or_create(name="مطاعم اختبار")
        self.role, _ = ActivityRole.objects.get_or_create(name="طباخ اختبار", activity=self.activity)
        self.prof, _ = Profession.objects.get_or_create(name="طباخ اختبار")

        self.employer = User.objects.create_user(
            username="779100001",
            phone="779100001",
            password="pass",
            full_name="صاحب عمل اختبار",
            role=User.Roles.SHOP_OWNER,
            city="صنعاء",
            verification_status=User.VerificationStatus.VERIFIED,
            profile_completed=True,
        )
        self.shop = ShopProfile.objects.create(
            user=self.employer,
            shop_name="مطعم الاختبار",
            activity=self.activity,
            address="شارع الزبيري - مبنى 5",
        )
        self.shop.roles.add(self.role)

        self.employer_plan = SubscriptionPlan.objects.create(
            name="باقة أصحاب العمل",
            target_role="employer",
            price=100,
            duration_days=30,
            job_posts_limit=5,
            applicant_unlocks_limit=3,
            is_active=True,
        )
        UserSubscription.objects.create(
            user=self.employer,
            plan=self.employer_plan,
            status=UserSubscription.Status.ACTIVE,
            end_date=timezone.now() + timedelta(days=30),
            is_paid=True,
        )

        self.worker = User.objects.create_user(
            username="779100002",
            phone="779100002",
            password="pass",
            full_name="عامل اختبار",
            role=User.Roles.WORKER,
            city="صنعاء",
            verification_status=User.VerificationStatus.VERIFIED,
            profile_completed=True,
        )
        self.worker_plan = SubscriptionPlan.objects.create(
            name="باقة العمال",
            target_role="worker",
            price=50,
            duration_days=30,
            job_requests_limit=2,
            is_active=True,
        )
        self.worker_sub = UserSubscription.objects.create(
            user=self.worker,
            plan=self.worker_plan,
            status=UserSubscription.Status.ACTIVE,
            end_date=timezone.now() + timedelta(days=30),
            is_paid=True,
        )
        self.wp = WorkerProfile.objects.create(
            user=self.worker,
            worker_type=WorkerProfile.WorkerType.PROFESSIONAL,
            profession=self.prof,
        )

    def test_post_only_endpoints_reject_get_with_405(self):
        from accounts.models import Notification, NotificationRecipient
        from jobs.models import Application, Job

        job = Job.objects.create(
            shop_owner=self.employer,
            title="وظيفة طباخ",
            activity=self.activity,
            activity_role=self.role,
            profession_required=self.prof,
        )
        app = Application.objects.create(job=job, worker=self.worker, message="جاهز")

        notif = Notification.objects.create(title="إشعار", message="رسالة")
        nr = NotificationRecipient.objects.create(user=self.employer, notification=notif)

        self.client.force_login(self.employer)
        self.assertEqual(self.client.get(reverse("jobs:application_decision", args=[app.pk, "accept"])).status_code, 405)
        self.assertEqual(self.client.get(reverse("accounts:notification_mark_read", args=[nr.pk])).status_code, 405)
        self.assertEqual(self.client.get(reverse("accounts:notification_delete", args=[nr.pk])).status_code, 405)

        # POST يعمل بشكل طبيعي
        resp_acc = self.client.post(reverse("jobs:application_decision", args=[app.pk, "accept"]))
        self.assertEqual(resp_acc.status_code, 302)
        app.refresh_from_db()
        self.assertEqual(app.status, Application.Status.ACCEPTED)

        resp_read = self.client.post(reverse("accounts:notification_mark_read", args=[nr.pk]))
        self.assertEqual(resp_read.status_code, 302)
        nr.refresh_from_db()
        self.assertTrue(nr.is_read)

        resp_del = self.client.post(reverse("accounts:notification_delete", args=[nr.pk]))
        self.assertEqual(resp_del.status_code, 302)
        nr.refresh_from_db()
        self.assertTrue(nr.is_deleted)

    def test_profile_unlock_only_on_post_and_session_idempotent(self):
        from django.core.files.uploadedfile import SimpleUploadedFile

        self.wp.cv_file = SimpleUploadedFile("cv.pdf", b"%PDF-1.4 test", content_type="application/pdf")
        self.wp.save()

        self.client.force_login(self.employer)
        profile_url = reverse("accounts:profile_detail", args=[self.worker.username])
        cv_url = reverse("accounts:worker_cv_download", args=[self.worker.pk])
        api_detail_url = reverse("accounts:api-workers-detail", args=[self.wp.pk])
        api_unlock_url = f"{api_detail_url}unlock/"

        # 1) GET على البروفايل و API و CV لا يخصم الرصيد
        r_get = self.client.get(profile_url)
        self.assertEqual(r_get.status_code, 200)
        self.assertContains(r_get, "اعرض بيانات التواصل")
        self.assertFalse(r_get.context["full_access"])

        r_api_get = self.client.get(api_detail_url)
        self.assertEqual(r_api_get.status_code, 200)
        self.assertNotIn("phone", r_api_get.json())

        r_cv_get = self.client.get(cv_url)
        self.assertEqual(r_cv_get.status_code, 403)

        sub = self.employer.get_active_subscription()
        self.assertEqual(sub.applicant_unlocks_used, 0)

        # 2) POST على البروفايل يخصم مرة واحدة فقط
        r_post1 = self.client.post(profile_url, {"action": "unlock_contact"})
        self.assertEqual(r_post1.status_code, 302)
        sub.refresh_from_db()
        self.assertEqual(sub.applicant_unlocks_used, 1)

        # 3) POST ثانٍ في نفس الجلسة (أو عبر API unlock) لا يخصم ثانياً
        r_post2 = self.client.post(profile_url, {"action": "unlock_contact"})
        self.assertEqual(r_post2.status_code, 302)
        r_api_unlock = self.client.post(api_unlock_url)
        self.assertEqual(r_api_unlock.status_code, 200)
        sub.refresh_from_db()
        self.assertEqual(sub.applicant_unlocks_used, 1)

        # بعد الفتح: GET البروفايل و CV و API تعرض البيانات
        r_after = self.client.get(profile_url)
        self.assertTrue(r_after.context["full_access"])
        r_cv_after = self.client.get(cv_url)
        self.assertIn(r_cv_after.status_code, (200, 302))
        self.wp.cv_file.delete(save=False)

    def test_api_get_shops_address_requires_directory_access_and_live_status_open_only(self):
        from accounts.models import UserSubscription
        from jobs.models import Job

        # عامل بدون اشتراك/رصيد (لا يملك صلاحية الدليل)
        self.worker_sub.status = UserSubscription.Status.CANCELLED
        self.worker_sub.save()

        self.client.force_login(self.worker)
        shops_url = reverse("jobs:api_get_shops", args=[self.activity.pk])
        resp_no_access = self.client.get(shops_url)
        self.assertEqual(resp_no_access.status_code, 200)
        items = resp_no_access.json()
        self.assertEqual(len(items), 1)
        self.assertNotIn("address", items[0])

        # عند توفر رصيد/صلاحية الدليل يرجّع address
        self.worker_sub.status = UserSubscription.Status.ACTIVE
        self.worker_sub.save()
        resp_with_access = self.client.get(shops_url)
        self.assertEqual(resp_with_access.json()[0]["address"], "شارع الزبيري - مبنى 5")

        # live_job_status يرجّع المفتوحة فقط ولا يرجّع المقفولة
        open_job = Job.objects.create(shop_owner=self.employer, title="مفتوحة", status=Job.Status.OPEN)
        closed_job = Job.objects.create(shop_owner=self.employer, title="مقفولة", status=Job.Status.CLOSED)
        expired_job = Job.objects.create(shop_owner=self.employer, title="منتهية", status=Job.Status.EXPIRED)

        live_url = reverse("jobs:live_job_status") + f"?ids={open_job.pk},{closed_job.pk},{expired_job.pk}"
        live_resp = self.client.get(live_url)
        self.assertEqual(live_resp.status_code, 200)
        jobs_map = live_resp.json()["jobs"]
        self.assertIn(str(open_job.pk), jobs_map)
        self.assertNotIn(str(closed_job.pk), jobs_map)
        self.assertNotIn(str(expired_job.pk), jobs_map)

    def test_expired_job_with_application_archived_and_visible_in_my_jobs_and_my_applications(self):
        from datetime import timedelta
        from django.core.management import call_command
        from django.utils import timezone
        from jobs.models import Application, Job

        # إنشاء وظيفة وتقديم عامل عليها وخصم حصته
        job = Job.objects.create(
            shop_owner=self.employer,
            title="طباخ محترف منتهية",
            activity=self.activity,
            activity_role=self.role,
            profession_required=self.prof,
            city="صنعاء",
            expires_at=timezone.now() + timedelta(days=5),
        )
        self.employer.use_job_post_quota()
        sub_emp = self.employer.get_active_subscription()
        self.assertEqual(sub_emp.job_posts_used, 1)

        self.client.force_login(self.worker)
        apply_resp = self.client.post(reverse("jobs:job_apply", args=[job.pk]), {"message": "أرغب بالعمل"})
        self.assertEqual(apply_resp.status_code, 302)
        self.worker_sub.refresh_from_db()
        self.assertEqual(self.worker_sub.job_requests_used, 1)

        # انتهاء الصلاحية ثم تشغيل التطهير
        Job.objects.filter(pk=job.pk).update(expires_at=timezone.now() - timedelta(hours=1))
        call_command("purge_expired")

        # تبقى الوظيفة والتقديم موجودين بحالة منتهية
        job.refresh_from_db()
        self.assertEqual(job.status, Job.Status.EXPIRED)
        self.assertIsNotNone(job.expired_at)
        self.assertTrue(Application.objects.filter(job=job, worker=self.worker).exists())

        # الحصص لا ترجع ولا تتأثر بعد الأرشفة
        self.worker_sub.refresh_from_db()
        self.assertEqual(self.worker_sub.job_requests_used, 1)
        sub_emp.refresh_from_db()
        self.assertEqual(sub_emp.job_posts_used, 1)

        # القائمة العامة للعمال والـ API تستثني المنتهية
        worker_list_resp = self.client.get(reverse("jobs:job_list"))
        self.assertNotContains(worker_list_resp, "طباخ محترف منتهية")
        api_list_resp = self.client.get(reverse("jobs:api-jobs-list"))
        self.assertEqual(len(api_list_resp.json()["results"]), 0)

        # "تقديماتي" للعامل تعرض الوظيفة المنتهية مع اسمها وتاريخها وحالتها
        my_apps_resp = self.client.get(reverse("jobs:my_seek_requests") + "?tab=apps")
        self.assertEqual(my_apps_resp.status_code, 200)
        self.assertContains(my_apps_resp, "طباخ محترف منتهية")
        self.assertContains(my_apps_resp, "منتهية")

        # "وظائفي" لصاحب العمل تعرض الوظيفة المنتهية مع شارة "منتهية"
        self.client.force_login(self.employer)
        emp_list_resp = self.client.get(reverse("jobs:job_list"))
        self.assertEqual(emp_list_resp.status_code, 200)
        self.assertContains(emp_list_resp, "طباخ محترف منتهية")
        self.assertContains(emp_list_resp, "منتهية")

    def test_api_patch_cannot_modify_expires_at_or_max_applicants(self):
        from jobs.models import Job

        self.client.force_login(self.employer)
        create_resp = self.client.post(
            reverse("jobs:api-jobs-list"),
            {
                "title": "عامل صيانة",
                "description": "وصف الوظيفة",
                "activity": self.activity.pk,
                "activity_role": self.role.pk,
                "profession_required": self.prof.pk,
                "city": "صنعاء",
            },
            format="json",
        )
        self.assertEqual(create_resp.status_code, 201)
        job_id = create_resp.json()["id"]
        job = Job.objects.get(pk=job_id)
        orig_expires_at = job.expires_at
        orig_max_applicants = job.max_applicants

        patch_resp = self.client.patch(
            reverse("jobs:api-jobs-detail", args=[job_id]),
            data='{"expires_at": null, "max_applicants": 0}',
            content_type="application/json",
        )
        self.assertEqual(patch_resp.status_code, 200)
        job.refresh_from_db()
        self.assertEqual(job.expires_at, orig_expires_at)
        self.assertEqual(job.max_applicants, orig_max_applicants)
