from datetime import timedelta

from django.test import TestCase
from django.urls import reverse
from django.utils import timezone
from rest_framework.test import APIClient

from accounts.models import (
    PlatformSettings,
    ShopActivity,
    ShopProfile,
    SubscriptionPlan,
    User,
    UserSubscription,
    WorkerProfile,
)
from accounts.permissions import can_view_shop_details, can_view_worker_details
from jobs.models import Job


class PermissionHelpersTests(TestCase):
    """اختبارات توحيد فحص الصلاحية: عامل بلا اشتراك، صاحب محل بلا توثيق، مشترك منتهي، ومستخدم عادي."""

    def setUp(self):
        self.ps = PlatformSettings.get_settings()
        self.ps.free_mode_enabled = False
        self.ps.free_trial_days = 0
        self.ps.save()

        self.activity, _ = ShopActivity.objects.get_or_create(name="مطعم")
        self.worker_plan = SubscriptionPlan.objects.create(
            name="باقة عامل",
            target_role=SubscriptionPlan.TargetRole.WORKER,
            price=10,
            duration_days=30,
            job_requests_limit=0,
            is_active=True,
        )
        self.employer_plan = SubscriptionPlan.objects.create(
            name="باقة صاحب عمل",
            target_role=SubscriptionPlan.TargetRole.EMPLOYER,
            price=20,
            duration_days=30,
            job_posts_limit=0,
            is_active=True,
        )

        # مستخدم عامل عادي موثق بلا اشتراك
        self.worker = User.objects.create_user(
            username="770000101",
            phone="770000101",
            password="pass",
            full_name="عامل تجريبي",
            role=User.Roles.WORKER,
            city="صنعاء",
            verification_status=User.VerificationStatus.VERIFIED,
            profile_completed=True,
            free_jobs_quota=0,
            free_seek_quota=0,
        )
        self.worker_profile = WorkerProfile.objects.create(
            user=self.worker,
            worker_type=WorkerProfile.WorkerType.PROFESSIONAL,
        )

        # صاحب محل موثق بلا اشتراك
        self.shop_owner = User.objects.create_user(
            username="770000102",
            phone="770000102",
            password="pass",
            full_name="صاحب محل",
            role=User.Roles.SHOP_OWNER,
            city="صنعاء",
            verification_status=User.VerificationStatus.VERIFIED,
            profile_completed=True,
            free_posts_quota=0,
            free_unlocks_quota=0,
        )
        self.shop_profile = ShopProfile.objects.create(
            user=self.shop_owner,
            shop_name="مطعم النور",
            activity=self.activity,
        )

        self.job = Job.objects.create(
            shop_owner=self.shop_owner,
            title="طباخ ماهر",
            activity=self.activity,
            description="وصف الوظيفة",
            city="صنعاء",
        )

    def test_worker_without_subscription(self):
        """عامل بلا اشتراك: لا يرى تفاصيل المحل أو الوظيفة في الدوال ولا في الـ API."""
        self.assertFalse(can_view_shop_details(self.worker, self.shop_owner, action="profile_open"))
        self.assertFalse(can_view_shop_details(self.worker, self.job, action="job_open"))

        api_client = APIClient()
        api_client.force_authenticate(user=self.worker)

        shops_resp = api_client.get(reverse("accounts:api-shops-list"))
        self.assertEqual(shops_resp.status_code, 200)
        self.assertTrue(shops_resp.data["results"][0]["is_locked"])

        job_resp = api_client.get(reverse("jobs:api-jobs-detail", args=[self.job.pk]))
        self.assertEqual(job_resp.status_code, 200)
        self.assertTrue(job_resp.data["is_locked"])

    def test_shop_owner_without_verification(self):
        """صاحب محل بلا توثيق (مكتمل البيانات بانتظار المراجعة أو مرفوض): محجوب عن تفاصيل العمال."""
        unverified_shop = User.objects.create_user(
            username="770000103",
            phone="770000103",
            password="pass",
            full_name="صاحب محل غير موثق",
            role=User.Roles.SHOP_OWNER,
            city="صنعاء",
            verification_status=User.VerificationStatus.PENDING,
            profile_completed=True,
        )
        ShopProfile.objects.create(user=unverified_shop, shop_name="محل غير موثق", activity=self.activity)
        UserSubscription.objects.create(
            user=unverified_shop,
            plan=self.employer_plan,
            start_date=timezone.now(),
            end_date=timezone.now() + timedelta(days=30),
            status=UserSubscription.Status.ACTIVE,
            is_paid=True,
        )

        self.assertFalse(can_view_worker_details(unverified_shop, self.worker))

        api_client = APIClient()
        api_client.force_authenticate(user=unverified_shop)
        workers_resp = api_client.get(reverse("accounts:api-workers-list"))
        self.assertEqual(workers_resp.status_code, 200)
        self.assertTrue(workers_resp.data["results"][0]["is_locked"])

        # المرفوض توثيقه محجوب أيضاً
        unverified_shop.verification_status = User.VerificationStatus.REJECTED
        unverified_shop.save(update_fields=["verification_status"])
        self.assertFalse(can_view_worker_details(unverified_shop, self.worker))

    def test_expired_subscriber(self):
        """مشترك منتهي (عامل وصاحب محل): لا يملك صلاحية عرض التفاصيل."""
        past = timezone.now() - timedelta(days=5)
        UserSubscription.objects.create(
            user=self.worker,
            plan=self.worker_plan,
            start_date=past - timedelta(days=30),
            end_date=past,
            status=UserSubscription.Status.EXPIRED,
            is_paid=True,
        )
        UserSubscription.objects.create(
            user=self.shop_owner,
            plan=self.employer_plan,
            start_date=past - timedelta(days=30),
            end_date=past,
            status=UserSubscription.Status.EXPIRED,
            is_paid=True,
        )

        self.assertFalse(can_view_shop_details(self.worker, self.shop_owner, action="profile_open"))
        self.assertFalse(can_view_shop_details(self.worker, self.job, action="job_open"))
        self.assertFalse(can_view_worker_details(self.shop_owner, self.worker))

        # profile_detail POST لصاحب محل منتهي الاشتراك يحوّله لصفحة الباقات
        self.client.force_login(self.shop_owner)
        resp = self.client.post(reverse("accounts:profile_detail", args=[self.worker.username]))
        self.assertRedirects(resp, reverse("jobs:subscription_plans"), fetch_redirect_response=False)

    def test_regular_user_active_subscription_and_unprivileged(self):
        """مستخدم عادي (مشترك موثق مقابل غير مشترك): المشترك يرى التفاصيل، وغير المشترك تُحجب عنه."""
        UserSubscription.objects.create(
            user=self.worker,
            plan=self.worker_plan,
            start_date=timezone.now(),
            end_date=timezone.now() + timedelta(days=30),
            status=UserSubscription.Status.ACTIVE,
            is_paid=True,
        )
        UserSubscription.objects.create(
            user=self.shop_owner,
            plan=self.employer_plan,
            start_date=timezone.now(),
            end_date=timezone.now() + timedelta(days=30),
            status=UserSubscription.Status.ACTIVE,
            is_paid=True,
        )

        self.assertTrue(can_view_shop_details(self.worker, self.shop_owner, action="profile_open"))
        self.assertTrue(can_view_shop_details(self.worker, self.job, action="job_open"))
        self.assertTrue(can_view_worker_details(self.shop_owner, self.worker))

        api_client = APIClient()
        api_client.force_authenticate(user=self.worker)
        job_resp = api_client.get(reverse("jobs:api-jobs-detail", args=[self.job.pk]))
        self.assertEqual(job_resp.status_code, 200)
        self.assertFalse(job_resp.data.get("is_locked", False))

        # مستخدم عادي غير موثق وبلا اشتراك (بقيود الإكمال)
        plain_user = User.objects.create_user(
            username="770000104",
            phone="770000104",
            password="pass",
            full_name="مستخدم عادي",
            role=User.Roles.WORKER,
            city="صنعاء",
            verification_status=User.VerificationStatus.PENDING,
            profile_completed=True,
            free_jobs_quota=0,
            free_seek_quota=0,
        )
        self.assertFalse(can_view_shop_details(plain_user, self.shop_owner, action="profile_open"))
        self.assertFalse(can_view_shop_details(plain_user, self.job, action="job_open"))

