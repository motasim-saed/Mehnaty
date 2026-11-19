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
