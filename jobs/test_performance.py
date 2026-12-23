from datetime import timedelta

from django.core.cache import cache
from django.test import TestCase
from django.urls import reverse
from django.utils import timezone
from rest_framework.test import APIClient

from accounts.models import (
    ActivityRole,
    InstitutionProfile,
    InstitutionType,
    PlatformSettings,
    Profession,
    ShopActivity,
    ShopProfile,
    SubscriptionPlan,
    User,
    UserSubscription,
    WorkerProfile,
)
from jobs.models import Application, DirectJobSeekRequest, Job
from jobs.services import get_seek_inbox_for_employer


class PerformanceAndPaginationTests(TestCase):
    """اختبارات تحسين صندوق طلبات البحث (SQL + كاش) وترقيم الصفحات في القوالب والـ API."""

    def setUp(self):
        cache.clear()
        self.ps = PlatformSettings.get_settings()
        self.ps.free_mode_enabled = True
        self.ps.save()

        self.act_food, _ = ShopActivity.objects.get_or_create(name="مطعم")
        self.act_repair, _ = ShopActivity.objects.get_or_create(name="ورشة صيانة")
        self.role_chef, _ = ActivityRole.objects.get_or_create(activity=self.act_food, name="طباخ")
        self.role_mech, _ = ActivityRole.objects.get_or_create(activity=self.act_repair, name="ميكانيكي")

        self.inst_type, _ = InstitutionType.objects.get_or_create(name="مدرسة")
        self.role_teacher, _ = ActivityRole.objects.get_or_create(
            institution_type=self.inst_type, name="معلم رياضيات", defaults={"is_academic": True}
        )

        self.prof_chef, _ = Profession.objects.get_or_create(name="طباخ")

        self.shop_owner = User.objects.create_user(
            username="771000201",
            phone="771000201",
            password="pass",
            full_name="صاحب مطعم",
            role=User.Roles.SHOP_OWNER,
            city="صنعاء",
            verification_status=User.VerificationStatus.VERIFIED,
            profile_completed=True,
        )
        self.shop = ShopProfile.objects.create(
            user=self.shop_owner,
            shop_name="مطعم السعادة",
            activity=self.act_food,
        )
        self.shop.roles.add(self.role_chef)

        self.inst_owner = User.objects.create_user(
            username="771000202",
            phone="771000202",
            password="pass",
            full_name="مدير مدرسة",
            role=User.Roles.INSTITUTION,
            city="صنعاء",
            verification_status=User.VerificationStatus.VERIFIED,
            profile_completed=True,
        )
        self.inst = InstitutionProfile.objects.create(
            user=self.inst_owner,
            institution_name="مدرسة النجاح",
            institution_type=self.inst_type,
        )
        self.inst.roles.add(self.role_teacher)

        self.worker = User.objects.create_user(
            username="771000203",
            phone="771000203",
            password="pass",
            full_name="باحث طباخ",
            role=User.Roles.WORKER,
            city="صنعاء",
            verification_status=User.VerificationStatus.VERIFIED,
            profile_completed=True,
        )
        WorkerProfile.objects.create(
            user=self.worker,
            worker_type=WorkerProfile.WorkerType.PROFESSIONAL,
            profession=self.prof_chef,
        )

    def test_seek_inbox_sql_filter_and_cache(self):
        """فلترة صندوق طلبات البحث في SQL حسب النشاط ونوع المؤسسة مع التخزين المؤقت وإبطاله."""
        matching_req = DirectJobSeekRequest.objects.create(
            user=self.worker,
            activity=self.act_food,
            activity_role=self.role_chef,
            seek_track="professional",
            city="صنعاء",
        )
        # طلب لنشاط آخر لا يجب أن يدخل صندوق المطعم
        DirectJobSeekRequest.objects.create(
            user=self.worker,
            activity=self.act_repair,
            activity_role=self.role_mech,
            seek_track="professional",
            city="صنعاء",
        )
        # طلب موجه لنوع المؤسسة
        inst_req = DirectJobSeekRequest.objects.create(
            user=self.worker,
            target_institution_type=self.inst_type,
            activity_role=self.role_teacher,
            seek_track="academic",
            city="صنعاء",
        )

        inbox_shop = get_seek_inbox_for_employer(self.shop_owner)
        self.assertEqual([item["request"].pk for item in inbox_shop], [matching_req.pk])

        # الاستدعاء الثاني يقرأ من الكاش دون استعلام DirectJobSeekRequest
        with self.assertNumQueries(2):
            cached_inbox = get_seek_inbox_for_employer(self.shop_owner)
        self.assertEqual(len(cached_inbox), 1)

        # صندوق المؤسسة يرى طلب نوع المؤسسة فقط
        inbox_inst = get_seek_inbox_for_employer(self.inst_owner)
        self.assertEqual([item["request"].pk for item in inbox_inst], [inst_req.pk])

        # تعديل حالة الطلب يبطل الكاش تلقائياً
        matching_req.status = DirectJobSeekRequest.Status.CLOSED
        matching_req.save()
        self.assertEqual(get_seek_inbox_for_employer(self.shop_owner), [])

    def test_views_and_drf_pagination(self):
        """ترقيم الصفحات في صفحة الوظائف، المتقدمين، التقديمات المستلمة، صندوق البحث، و DRF API."""
        jobs = [
            Job.objects.create(
                shop_owner=self.shop_owner,
                title=f"وظيفة طباخ {i}",
                activity=self.act_food,
                activity_role=self.role_chef,
                profession_required=self.prof_chef,
                description="وصف",
                city="صنعاء",
            )
            for i in range(22)
        ]

        # DRF API pagination (PAGE_SIZE = 20)
        api_client = APIClient()
        api_client.force_authenticate(user=self.worker)
        p1 = api_client.get(reverse("jobs:api-jobs-list"))
        self.assertEqual(p1.status_code, 200)
        self.assertEqual(p1.data["count"], 22)
        self.assertEqual(len(p1.data["results"]), 20)
        p2 = api_client.get(reverse("jobs:api-jobs-list") + "?page=2")
        self.assertEqual(p2.status_code, 200)
        self.assertEqual(len(p2.data["results"]), 2)

        # job_list (صاحب العمل)
        self.client.force_login(self.shop_owner)
        jl_p1 = self.client.get(reverse("jobs:job_list"))
        self.assertEqual(jl_p1.status_code, 200)
        self.assertEqual(len(jl_p1.context["page_obj"]), 20)
        jl_p2 = self.client.get(reverse("jobs:job_list") + "?page=2")
        self.assertEqual(len(jl_p2.context["page_obj"]), 2)

        # received_applications و employer_applicants (22 متقدم)
        target_job = jobs[0]
        for i in range(22):
            w = User.objects.create_user(
                username=f"772000{i:03d}",
                phone=f"772000{i:03d}",
                password="pass",
                full_name=f"عامل {i}",
                role=User.Roles.WORKER,
                city="صنعاء",
                verification_status=User.VerificationStatus.VERIFIED,
                profile_completed=True,
            )
            WorkerProfile.objects.create(
                user=w,
                worker_type=WorkerProfile.WorkerType.PROFESSIONAL,
                profession=self.prof_chef,
            )
            Application.objects.create(job=target_job, worker=w)
            DirectJobSeekRequest.objects.create(
                user=w,
                activity=self.act_food,
                activity_role=self.role_chef,
                seek_track="professional",
                city="صنعاء",
            )

        rec_p1 = self.client.get(reverse("jobs:received_applications", args=[target_job.pk]))
        self.assertEqual(rec_p1.status_code, 200)
        self.assertEqual(len(rec_p1.context["page_obj"]), 20)
        rec_p2 = self.client.get(reverse("jobs:received_applications", args=[target_job.pk]) + "?page=2")
        self.assertEqual(len(rec_p2.context["page_obj"]), 2)

        emp_p1 = self.client.get(reverse("jobs:employer_applicants"))
        self.assertEqual(emp_p1.status_code, 200)
        self.assertEqual(len(emp_p1.context["page_obj"]), 20)
        emp_p2 = self.client.get(reverse("jobs:employer_applicants") + "?page=2")
        self.assertEqual(len(emp_p2.context["page_obj"]), 2)

        inbox_p1 = self.client.get(reverse("jobs:seek_inbox"))
        self.assertEqual(inbox_p1.status_code, 200)
        self.assertEqual(inbox_p1.context["total"], 22)
        self.assertEqual(len(inbox_p1.context["page_obj"]), 20)
        self.assertEqual(inbox_p1.context["page_obj"][0]["role_total"], 22)
        inbox_p2 = self.client.get(reverse("jobs:seek_inbox") + "?page=2")
        self.assertEqual(len(inbox_p2.context["page_obj"]), 2)
        self.assertEqual(inbox_p2.context["page_obj"][0]["role_total"], 22)

        # worker_list pagination (23 workers total including self.worker)
        wl_p1 = self.client.get(reverse("accounts:worker_list"))
        self.assertEqual(wl_p1.status_code, 200)
        self.assertEqual(len(wl_p1.context["page_obj"]), 20)
        wl_p2 = self.client.get(reverse("accounts:worker_list") + "?page=2")
        self.assertEqual(wl_p2.status_code, 200)
        self.assertEqual(len(wl_p2.context["page_obj"]), 2)

