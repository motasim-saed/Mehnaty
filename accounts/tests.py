import json
from datetime import timedelta
from unittest.mock import patch

from django.core.cache import cache
from django.test import Client, TestCase, override_settings
from django.urls import reverse
from django.utils import timezone

from accounts.auth_flow import PENDING_FLOW_COOKIE
from accounts.models import (
    PlatformSettings,
    ShopProfile,
    SubscriptionPlan,
    User,
    UserSubscription,
    WebPushDevice,
    WorkerProfile,
)


class WebPushSubscriptionTests(TestCase):
    def setUp(self):
        self.user = User.objects.create_user(
            username="push_user",
            password="test-pass-123",
            role=User.Roles.WORKER,
            phone="770000000",
        )
        self.client.force_login(self.user)

    def test_status_is_false_without_devices(self):
        response = self.client.get(reverse("accounts:api_push_status"))
        self.assertEqual(response.status_code, 200)
        self.assertEqual(response.json(), {"ok": True, "subscribed": False, "devices_count": 0})

    def test_subscribe_then_status_then_unsubscribe(self):
        subscribe_response = self.client.post(
            reverse("accounts:api_push_subscribe"),
            data=json.dumps({
                "endpoint": "https://example.com/push/abc",
                "keys": {"p256dh": "key", "auth": "auth"},
            }),
            content_type="application/json",
        )
        self.assertEqual(subscribe_response.status_code, 200)
        self.assertTrue(subscribe_response.json()["ok"])
        self.assertEqual(WebPushDevice.objects.filter(user=self.user).count(), 1)

        status_response = self.client.get(reverse("accounts:api_push_status"))
        self.assertTrue(status_response.json()["subscribed"])
        self.assertEqual(status_response.json()["devices_count"], 1)

        unsubscribe_response = self.client.post(
            reverse("accounts:api_push_unsubscribe"),
            data=json.dumps({"endpoint": "https://example.com/push/abc"}),
            content_type="application/json",
        )
        self.assertEqual(unsubscribe_response.status_code, 200)
        self.assertEqual(unsubscribe_response.json()["deleted"], 1)
        self.assertEqual(WebPushDevice.objects.filter(user=self.user).count(), 0)

    def test_unsubscribe_only_deletes_own_devices(self):
        other_user = User.objects.create_user(
            username="other_user",
            password="test-pass-456",
            role=User.Roles.WORKER,
            phone="770000001",
        )
        WebPushDevice.objects.create(user=self.user, endpoint="https://example.com/push/mine")
        WebPushDevice.objects.create(user=other_user, endpoint="https://example.com/push/other")

        response = self.client.post(
            reverse("accounts:api_push_unsubscribe"),
            data=json.dumps({}),
            content_type="application/json",
        )
        self.assertEqual(response.status_code, 200)
        self.assertEqual(response.json()["deleted"], 1)
        self.assertEqual(WebPushDevice.objects.filter(user=other_user).count(), 1)

    def test_notifications_page_shows_subscription_state(self):
        WebPushDevice.objects.create(user=self.user, endpoint="https://example.com/push/mine")
        response = self.client.get(reverse("accounts:notifications"))
        self.assertEqual(response.status_code, 200)
        self.assertTrue(response.context["push_subscribed"])
        self.assertEqual(response.context["push_devices_count"], 1)
        self.assertNotContains(response, 'id="pushSettingsCard"')
        self.assertNotContains(response, 'id="btnPushToggle"')
        self.assertContains(response, 'id="pushNotifNotice"')
        self.assertContains(response, "تفعيل من الإعدادات")

        settings_response = self.client.get(reverse("accounts:settings"))
        self.assertEqual(settings_response.status_code, 200)
        self.assertContains(settings_response, 'id="pushSettingsCard"')
        self.assertContains(settings_response, 'id="btnPushToggle"')
        self.assertTrue(settings_response.context["push_subscribed"])
        self.assertContains(settings_response, "مفعّلة")
        self.assertContains(settings_response, "إيقاف")


class LegalContactLinksTests(TestCase):
    def test_contact_numbers_are_hidden_behind_icons(self):
        for url_name in ("privacy", "terms"):
            with self.subTest(url_name=url_name):
                response = self.client.get(reverse(f"accounts:{url_name}"))
                self.assertEqual(response.status_code, 200)
                self.assertContains(response, 'class="legal-contact-links"')
                self.assertContains(response, "legal-contact-icon whatsapp")
                self.assertContains(response, "legal-contact-icon phone")
                self.assertContains(response, "https://wa.me/")
                self.assertContains(response, "tel:")
                self.assertNotContains(response, "واتساب:")


@patch("accounts.views.get_gateway_sim_info", return_value={"sim_number": "771511800", "online": True})
@patch("accounts.views.reset_phone_lockout", return_value=None)
@patch("accounts.views.record_failed_attempt", return_value={"is_locked": False, "attempts_left": 4, "failed_attempts": 1, "total_failed": 1, "tier": 0})
@patch("accounts.views.get_phone_lockout_status", return_value={"is_locked": False, "is_permanent": False, "remaining_seconds": 0, "tier": 0, "failed_attempts": 0, "attempts_left": 5, "total_failed": 0, "tier_label": ""})
@patch("accounts.views.mark_sms_verified", return_value=True)
@patch("accounts.views.send_sms_otp", return_value={"success": True})
class AuthProgressAndOtpFlowTests(TestCase):
    def setUp(self):
        from accounts.models import (
            College,
            InstitutionType,
            Profession,
            ProfessionCategory,
            ShopActivity,
            ShopActivityCategory,
            Skill,
            Specialization,
        )

        cache.clear()

    def _create_pending_worker(self, phone="771234567", worker_type=WorkerProfile.WorkerType.ACADEMIC):
        user = User.objects.create_user(
            username=phone,
            phone=phone,
            role=User.Roles.WORKER,
            full_name="أحمد علي",
            is_active=False,
        )
        user.set_unusable_password()
        user.save()
        WorkerProfile.objects.create(user=user, worker_type=worker_type)
        return user

    def _issue_pending_otp_via_forgot_or_register(self, user, purpose="register"):
        """إصدار رمز تحقق عبر البنية الفعلية لـ _issue_otp مع استخراج الكوكي الموقّع."""
        from django.test import RequestFactory
        from accounts.views import _issue_otp

        req = RequestFactory().get("/")
        req.session = self.client.session
        code = _issue_otp(req, user, purpose=purpose)
        req.session.save()
        return code

    def test_resume_verify_otp_and_set_password_after_browser_exit(self, mock_send, *_):
        user = self._create_pending_worker("771111222")
        # محاكاة تسجيل غير مكتمل: إرسال رقم موجود غير مفعّل أو دخول verify_otp ليحفظ التقدم والكوكي
        self._issue_pending_otp_via_forgot_or_register(user, purpose="register")
        # زيارة صفحة التحقق للحصول على الكوكي الموقّع للاستجابة
        verify_get = self.client.get(reverse("accounts:verify_otp"))
        self.assertEqual(verify_get.status_code, 200)

        user.refresh_from_db()
        self.assertTrue(user.pending_otp_code)
        self.assertEqual(user.auth_progress_step, User.AuthProgressStep.VERIFY_OTP)
        self.assertIn(PENDING_FLOW_COOKIE, verify_get.cookies)
        pending_cookie = verify_get.cookies[PENDING_FLOW_COOKIE].value

        # محاكاة إغلاق المتصفح وفقدان الجلسة والكاش مع بقاء الكوكي الموقّع فقط
        cache.clear()
        fresh_client = Client()
        fresh_client.cookies[PENDING_FLOW_COOKIE] = pending_cookie

        home_resp = fresh_client.get(reverse("home"))
        self.assertRedirects(home_resp, reverse("accounts:verify_otp"), fetch_redirect_response=False)

        # إدخال الرمز الصحيح والانتقال لشاشة تعيين كلمة المرور
        verify_resp = fresh_client.post(reverse("accounts:verify_otp"), {"code": user.pending_otp_code})
        self.assertRedirects(verify_resp, reverse("accounts:set_password"), fetch_redirect_response=False)

        user.refresh_from_db()
        self.assertTrue(user.is_active)
        self.assertEqual(user.pending_otp_code, "")
        self.assertEqual(user.auth_progress_step, User.AuthProgressStep.SET_PASSWORD)
        set_pw_cookie = verify_resp.cookies[PENDING_FLOW_COOKIE].value

        # محاكاة الخروج مرة أخرى من شاشة تعيين كلمة المرور والعودة للرئيسية
        fresh_client2 = Client()
        fresh_client2.cookies[PENDING_FLOW_COOKIE] = set_pw_cookie
        home_resp2 = fresh_client2.get(reverse("home"))
        self.assertRedirects(home_resp2, reverse("accounts:set_password"), fetch_redirect_response=False)

        # تعيين كلمة المرور والانتقال التلقائي للوحة التحكم (لإكمال البيانات لاحقاً)
        pw_resp = fresh_client2.post(
            reverse("accounts:set_password"),
            {"password1": "secret123", "password2": "secret123"},
        )
        self.assertRedirects(pw_resp, reverse("accounts:dashboard"), fetch_redirect_response=False)

        user.refresh_from_db()
        self.assertTrue(user.check_password("secret123"))
        self.assertEqual(user.auth_progress_step, User.AuthProgressStep.COMPLETED)

    def test_enter_registration_otp_in_login_screen_redirects_to_set_password(self, *_):
        user = self._create_pending_worker("772222333")
        # إصدار رمز وحفظه في قاعدة البيانات فقط (مع مسح الجلسة والكاش)
        otp_code = self._issue_pending_otp_via_forgot_or_register(user, purpose="register")
        cache.clear()

        fresh_client = Client()
        login_resp = fresh_client.post(
            reverse("accounts:login"),
            {"phone": "772222333", "password": otp_code},
        )
        self.assertRedirects(login_resp, reverse("accounts:set_password"), fetch_redirect_response=False)
        user.refresh_from_db()
        self.assertTrue(user.is_active)
        self.assertEqual(user.auth_progress_step, User.AuthProgressStep.SET_PASSWORD)

    def test_forgot_password_keeps_old_password_until_reset_and_allows_otp_on_login(self, *_):
        user = User.objects.create_user(
            username="773333444",
            phone="773333444",
            password="oldPassword99",
            role=User.Roles.SHOP_OWNER,
            full_name="محمد التاجر",
            is_active=True,
            onboarding_completed=True,
        )

        # طلب نسيت كلمة المرور
        forgot_resp = self.client.post(reverse("accounts:forgot_password"), {"phone": "773333444"})
        self.assertRedirects(forgot_resp, reverse("accounts:verify_otp"), fetch_redirect_response=False)

        user.refresh_from_db()
        self.assertTrue(user.has_usable_password())
        self.assertTrue(user.password_reset_pending)
        self.assertTrue(user.pending_otp_code)
        otp_code = user.pending_otp_code

        # قبل التحقق: كلمة المرور القديمة ما زالت تعمل وتسجّل الدخول وتلغي حالة الاستعادة المعلقة
        cache.clear()
        old_pw_client = Client()
        old_pw_resp = old_pw_client.post(
            reverse("accounts:login"),
            {"phone": "773333444", "password": "oldPassword99"},
        )
        self.assertRedirects(old_pw_resp, reverse("accounts:dashboard"), fetch_redirect_response=False)
        user.refresh_from_db()
        self.assertFalse(user.password_reset_pending)

        # طلب استعادة كلمة المرور مرة أخرى لإتمام مسار التحقق عبر OTP وتعيين كلمة مرور جديدة
        forgot_resp2 = self.client.post(reverse("accounts:forgot_password"), {"phone": "773333444"})
        self.assertRedirects(forgot_resp2, reverse("accounts:verify_otp"), fetch_redirect_response=False)
        user.refresh_from_db()
        otp_code = user.pending_otp_code

        # إدخال رمز التحقق الصحيح في شاشة تسجيل الدخول
        fresh_client = Client()
        otp_login_resp = fresh_client.post(
            reverse("accounts:login"),
            {"phone": "773333444", "password": otp_code},
        )
        self.assertRedirects(otp_login_resp, reverse("accounts:set_password"), fetch_redirect_response=False)

        # تعيين كلمة مرور جديدة والانتقال للوحة التحكم
        reset_done = fresh_client.post(
            reverse("accounts:set_password"),
            {"password1": "newPassword88", "password2": "newPassword88"},
        )
        self.assertRedirects(reset_done, reverse("accounts:dashboard"), fetch_redirect_response=False)

        user.refresh_from_db()
        self.assertFalse(user.password_reset_pending)
        self.assertTrue(user.check_password("newPassword88"))
        self.assertFalse(user.check_password("oldPassword99"))

        # بعد التحقق وتعيين كلمة المرور الجديدة: القديمة تفشل في تسجيل الدخول
        after_reset_client = Client()
        old_pw_fail_resp = after_reset_client.post(
            reverse("accounts:login"),
            {"phone": "773333444", "password": "oldPassword99"},
        )
        self.assertEqual(old_pw_fail_resp.status_code, 200)

    def test_expired_otp_in_login_redirects_to_verify_otp(self, *_):
        user = self._create_pending_worker("774444555")
        user.pending_otp_code = "5678"
        user.pending_otp_purpose = "register"
        user.pending_otp_issued_at = timezone.now() - timedelta(minutes=20)
        user.pending_otp_expires_at = timezone.now() - timedelta(minutes=10)
        user.auth_progress_step = User.AuthProgressStep.VERIFY_OTP
        user.save()

        resp = self.client.post(
            reverse("accounts:login"),
            {"phone": "774444555", "password": "5678"},
        )
        self.assertRedirects(resp, reverse("accounts:verify_otp"), fetch_redirect_response=False)

    def test_authenticated_user_resumes_last_visited_screen(self, *_):
        user = User.objects.create_user(
            username="775555666",
            phone="775555666",
            password="userPass123",
            role=User.Roles.WORKER,
            full_name="سالم المهني",
            is_active=True,
            onboarding_completed=True,
        )
        WorkerProfile.objects.create(user=user, worker_type=WorkerProfile.WorkerType.PROFESSIONAL)
        self.client.force_login(user)

        profile_url = reverse("accounts:profile_detail", kwargs={"username": user.username})
        resp = self.client.get(profile_url)
        self.assertEqual(resp.status_code, 200)

        user.refresh_from_db()
        self.assertEqual(user.last_visited_url, profile_url)

        home_resp = self.client.get(reverse("home"))
        self.assertRedirects(home_resp, profile_url, fetch_redirect_response=False)

    def test_clear_flow_on_home_renders_landing_page(self, *_):
        user = self._create_pending_worker("776666777")
        self._issue_pending_otp_via_forgot_or_register(user, purpose="register")
        resp = self.client.get(reverse("accounts:verify_otp"))
        self.assertIn(PENDING_FLOW_COOKIE, resp.cookies)

        home_resp = self.client.get(reverse("home") + "?clear_flow=1")
        self.assertEqual(home_resp.status_code, 200)
        self.assertEqual(home_resp.cookies[PENDING_FLOW_COOKIE].value, "")

    def test_new_user_otp_and_login_stays_pending_until_admin_approval(self, *_):
        user = self._create_pending_worker("779300099")
        self._issue_pending_otp_via_forgot_or_register(user, purpose="register")
        self.client.get(reverse("accounts:verify_otp"))
        user.refresh_from_db()

        verify_resp = self.client.post(reverse("accounts:verify_otp"), {"code": user.pending_otp_code})
        self.assertRedirects(verify_resp, reverse("accounts:set_password"), fetch_redirect_response=False)
        user.refresh_from_db()
        self.assertTrue(user.is_active)
        self.assertEqual(user.verification_status, User.VerificationStatus.PENDING)

        user.set_password("test-pass-123")
        user.save(update_fields=["password"])
        self.client.logout()
        self.assertTrue(self.client.login(username="779300099", password="test-pass-123"))
        user.refresh_from_db()
        self.assertEqual(user.verification_status, User.VerificationStatus.PENDING)

        admin_user = User.objects.create_superuser(
            username="admin_approver_99",
            phone="779300098",
            password="adminPass123",
            full_name="مدير الاعتماد",
        )
        self.client.force_login(admin_user)
        approve_resp = self.client.post(
            reverse("accounts:review_applicant", args=[user.pk]),
            {"action": "approve"},
        )
        self.assertIn(approve_resp.status_code, (200, 302))
        user.refresh_from_db()
        self.assertEqual(user.verification_status, User.VerificationStatus.VERIFIED)


class SubscriptionVisibilityAndCounterResetTests(TestCase):
    def setUp(self):
        from accounts.models import (
            College,
            InstitutionType,
            Profession,
            ProfessionCategory,
            ShopActivity,
            ShopActivityCategory,
            Skill,
            Specialization,
        )

        cache.clear()
        self.gift_worker_plan = SubscriptionPlan.objects.create(
            name="باقة الهدية للكوادر",
            target_role=SubscriptionPlan.TargetRole.WORKER,
            duration_days=7,
            price=0,
            is_free=True,
            job_requests_limit=3,
            direct_seek_limit=2,
            is_active=True,
            order=1,
        )
        self.paid_worker_plan = SubscriptionPlan.objects.create(
            name="الباقة الذهبية للكوادر",
            target_role=SubscriptionPlan.TargetRole.WORKER,
            duration_days=30,
            price=5000,
            is_free=False,
            job_requests_limit=20,
            direct_seek_limit=10,
            is_active=True,
            order=2,
        )
        self.gift_employer_plan = SubscriptionPlan.objects.create(
            name="باقة الهدية للمنشآت",
            target_role=SubscriptionPlan.TargetRole.EMPLOYER,
            duration_days=7,
            price=0,
            is_free=True,
            job_posts_limit=4,
            applicant_unlocks_limit=6,
            is_active=True,
            order=1,
        )
        self.paid_employer_plan = SubscriptionPlan.objects.create(
            name="باقة الأعمال المفتوحة",
            target_role=SubscriptionPlan.TargetRole.EMPLOYER,
            duration_days=30,
            price=10000,
            is_free=False,
            job_posts_limit=0,
            applicant_unlocks_limit=0,
            is_active=True,
            order=2,
        )
        ps = PlatformSettings.get_settings()
        ps.free_mode_enabled = False
        ps.default_plan_professional = self.gift_worker_plan
        ps.default_plan_shop = self.gift_employer_plan
        ps.save()

    def tearDown(self):
        cache.clear()
        super().tearDown()

    def _make_worker(self, phone="778000001"):
        user = User.objects.create_user(
            username=phone,
            phone=phone,
            password="test-pass-123",
            role=User.Roles.WORKER,
            full_name="عامل تجريبي",
            is_active=True,
            onboarding_completed=True,
            verification_status=User.VerificationStatus.VERIFIED,
        )
        WorkerProfile.objects.create(user=user, worker_type=WorkerProfile.WorkerType.PROFESSIONAL)
        user.apply_default_plan("professional")
        return user

    def _make_shop_owner(self, phone="778000002"):
        user = User.objects.create_user(
            username=phone,
            phone=phone,
            password="test-pass-123",
            role=User.Roles.SHOP_OWNER,
            full_name="صاحب محل تجريبي",
            is_active=True,
            onboarding_completed=True,
            verification_status=User.VerificationStatus.VERIFIED,
        )
        ShopProfile.objects.create(user=user, shop_name="محل تجريبي")
        user.apply_default_plan()
        return user

    def test_gift_plan_appears_once_while_active_then_disappears_and_zeros_counters_on_expiry(self):
        worker = self._make_worker("778100001")
        self.client.force_login(worker)

        # أثناء السريان: تظهر باقة الهدية مرة واحدة كاشتراك حالي والعدادات مفعلة
        plans_url = reverse("jobs:subscription_plans")
        active_plans_resp = self.client.get(plans_url)
        self.assertEqual(active_plans_resp.status_code, 200)
        worker_plan_ids = [p.id for p in active_plans_resp.context["worker_plans"]]
        self.assertIn(self.gift_worker_plan.id, worker_plan_ids)
        self.assertIn(self.paid_worker_plan.id, worker_plan_ids)

        dash_resp = self.client.get(reverse("accounts:dashboard"))
        self.assertEqual(dash_resp.status_code, 200)
        self.assertContains(dash_resp, 'data-counter-value="job_requests">3<')
        self.assertContains(dash_resp, 'data-counter-value="direct_seek">2<')

        # عند انتهاء الباقة المجانية
        sub = worker.subscriptions.first()
        sub.end_date = timezone.now() - timedelta(hours=1)
        sub.save()

        # 1) تختفي الباقة المجانية من قائمة الاشتراكات ومن الحساب
        expired_plans_resp = self.client.get(plans_url)
        self.assertEqual(expired_plans_resp.status_code, 200)
        expired_worker_plan_ids = [p.id for p in expired_plans_resp.context["worker_plans"]]
        self.assertNotIn(self.gift_worker_plan.id, expired_worker_plan_ids)
        self.assertIn(self.paid_worker_plan.id, expired_worker_plan_ids)
        self.assertFalse(expired_plans_resp.context["subscription_info"]["is_active"])

        # 2) تصفير العدادات في شاشة الاشتراكات (البطاقة المخصصة للاشتراك)
        self.assertContains(expired_plans_resp, '<span data-counter-value="job_requests">0</span> متبقي')
        self.assertContains(expired_plans_resp, '<span data-counter-value="direct_seek">0</span> متبقي')

        # 3) تصفير العدادات في البطاقة العلوية الدائمة على أي صفحة
        expired_dash_resp = self.client.get(reverse("accounts:dashboard"))
        self.assertEqual(expired_dash_resp.status_code, 200)
        self.assertContains(expired_dash_resp, 'data-counter-value="job_requests">0<')
        self.assertContains(expired_dash_resp, 'data-counter-value="direct_seek">0<')

        # 4) واجهة التحديث اللحظي تعيد تصفير العدادات وتحدّث الحالة في قاعدة البيانات
        counters_resp = self.client.get(reverse("accounts:subscription_counters")).json()
        self.assertFalse(counters_resp["is_active"])
        self.assertEqual(
            {c["key"]: c["remaining"] for c in counters_resp["counters"]},
            {"job_requests": 0, "direct_seek": 0},
        )
        worker.refresh_from_db()
        sub.refresh_from_db()
        self.assertFalse(worker.is_subscribed)
        self.assertEqual(sub.status, UserSubscription.Status.EXPIRED)
        self.assertFalse(worker.has_job_application_quota())
        self.assertFalse(worker.has_seek_request_quota())

    def test_employer_paid_unlimited_plan_expiry_zeros_unlocks_and_jobs_counters(self):
        shop = self._make_shop_owner("778100002")
        # إنهاء الباقة الهدية السابقة وتفعيل باقة مدفوعة غير محدودة فوق حساب صاحب المحل
        shop.subscriptions.update(
            end_date=timezone.now() - timedelta(days=1),
            status=UserSubscription.Status.EXPIRED,
        )
        paid_sub = UserSubscription.objects.create(
            user=shop,
            plan=self.paid_employer_plan,
            start_date=timezone.now() - timedelta(days=1),
            end_date=timezone.now() + timedelta(days=29),
            status=UserSubscription.Status.ACTIVE,
            is_paid=True,
        )
        self.client.force_login(shop)

        # قبل الانتهاء: العداد غير محدود وباقة الهدية مخفية لأن لديه باقة مدفوعة نشطة
        plans_active = self.client.get(reverse("jobs:subscription_plans"))
        self.assertNotIn(self.gift_employer_plan.id, [p.id for p in plans_active.context["employer_plans"]])
        self.assertTrue(plans_active.context["subscription_info"]["is_active"])

        # انتهاء الباقة المدفوعة (مع إبقاء الحالة ACTIVE في DB لاختبار المزامنة التلقائية)
        UserSubscription.objects.filter(pk=paid_sub.pk).update(
            end_date=timezone.now() - timedelta(minutes=5),
            status=UserSubscription.Status.ACTIVE,
        )

        # التحقق من البطاقة العلوية الدائمة (فتح ملفات/بطائق + إعلانات الوظائف = 0)
        dash_resp = self.client.get(reverse("accounts:dashboard"))
        self.assertEqual(dash_resp.status_code, 200)
        self.assertContains(dash_resp, 'data-counter-value="job_posts">0<')
        self.assertContains(dash_resp, 'data-counter-value="unlocks">0<')

        # التحقق من شاشة الاشتراكات (تصفير العدادات وعدم عودة الباقة المجانية)
        plans_expired = self.client.get(reverse("jobs:subscription_plans"))
        self.assertEqual(plans_expired.status_code, 200)
        self.assertNotIn(self.gift_employer_plan.id, [p.id for p in plans_expired.context["employer_plans"]])
        self.assertContains(plans_expired, '<span data-counter-value="job_posts">0</span> متبقي')
        self.assertContains(plans_expired, '<span data-counter-value="unlocks">0</span> متبقي')

        # التحقق من API العدادات الحية وصلاحيات الحساب
        counters_resp = self.client.get(reverse("accounts:subscription_counters")).json()
        self.assertFalse(counters_resp["is_active"])
        self.assertEqual(
            {c["key"]: c["remaining"] for c in counters_resp["counters"]},
            {"job_posts": 0, "unlocks": 0},
        )
        self.assertFalse(shop.can_post_job())
        self.assertFalse(shop.has_full_directory_access())
        self.assertEqual(shop.get_directory_unlock_stats()["remaining"], 0)

    def test_without_default_plan_has_no_legacy_trial_and_zero_counters(self):
        ps = PlatformSettings.get_settings()
        ps.default_plan_professional = None
        ps.save()

        worker = User.objects.create_user(
            username="778100003",
            phone="778100003",
            password="test-pass-123",
            role=User.Roles.WORKER,
            full_name="عامل بدون باقة افتراضية",
            is_active=True,
            onboarding_completed=True,
            verification_status=User.VerificationStatus.VERIFIED,
        )
        WorkerProfile.objects.create(user=worker, worker_type=WorkerProfile.WorkerType.PROFESSIONAL)
        worker.apply_default_plan("professional")

        self.assertFalse(worker.subscriptions.exists())
        self.assertFalse(worker.is_trial_period_active())

        self.client.force_login(worker)
        plans_resp = self.client.get(reverse("jobs:subscription_plans"))
        self.assertContains(plans_resp, '<span data-counter-value="job_requests">0</span> متبقي')
        self.assertContains(plans_resp, '<span data-counter-value="direct_seek">0</span> متبقي')

        dash_resp = self.client.get(reverse("accounts:dashboard"))
        self.assertContains(dash_resp, 'data-counter-value="job_requests">0<')
        self.assertContains(dash_resp, 'data-counter-value="direct_seek">0<')


class QuestionSkillOptionSyncTests(TestCase):
    def setUp(self):
        from accounts.models import College, Skill, SkillOption, Specialization, WorkerProfile

        self.college = College.objects.create(name="كلية الحاسوب")
        self.spec = Specialization.objects.create(college=self.college, name="برمجة")
        self.user = User.objects.create_user(
            username="worker_skill_test",
            phone="770000222",
            password="pass",
            role=User.Roles.WORKER,
            verification_status="verified",
        )
        self.profile = WorkerProfile.objects.create(
            user=self.user,
            worker_type=WorkerProfile.WorkerType.ACADEMIC,
            spec_main=self.spec,
        )

        self.q_skill = Skill.objects.create(
            name="لغات برمجة",
            question="ما لغات البرمجة التي تتقنها؟",
            display_mode=Skill.DisplayMode.QUESTION,
            is_active=True,
        )
        self.q_skill.specializations.add(self.spec)
        self.opt_py = SkillOption.objects.create(skill=self.q_skill, label="بايثون", order=1)
        self.opt_js = SkillOption.objects.create(skill=self.q_skill, label="جافاسكربت", order=2)

        self.q_skill_ignored = Skill.objects.create(
            name="قواعد بيانات",
            question="أي قواعد بيانات تستخدم؟",
            display_mode=Skill.DisplayMode.QUESTION,
            is_active=True,
        )
        self.q_skill_ignored.specializations.add(self.spec)
        self.opt_sql = SkillOption.objects.create(skill=self.q_skill_ignored, label="بوستجرس", order=1)

        self.client = Client()
        self.client.force_login(self.user)

    def test_options_saved_as_separate_skills_with_parent_name(self):
        from accounts.models import Skill

        py_skill = Skill.objects.filter(code=f"opt_{self.opt_py.pk}").first()
        js_skill = Skill.objects.filter(code=f"opt_{self.opt_js.pk}").first()
        self.assertIsNotNone(py_skill)
        self.assertIsNotNone(js_skill)
        self.assertEqual(py_skill.name, "لغات برمجة — بايثون")
        self.assertEqual(js_skill.name, "لغات برمجة — جافاسكربت")
        self.assertIn(self.spec, py_skill.specializations.all())

    def test_onboarding_saves_selected_options_ignores_unselected_and_persists_on_revisit(self):
        from accounts.models import Skill

        url = reverse("accounts:academic_onboarding_skills")
        # المستخدم يختار خيارين من "لغات برمجة" ويتجاهل "قواعد بيانات"
        res = self.client.post(
            url,
            {
                "skills": [str(self.q_skill.pk), str(self.q_skill_ignored.pk)],
                f"skill_option_{self.q_skill.pk}": [str(self.opt_py.pk), str(self.opt_js.pk)],
                "action": "save",
            },
        )
        self.assertEqual(res.status_code, 302)

        saved_names = set(self.profile.skills.values_list("name", flat=True))
        self.assertIn("لغات برمجة — بايثون", saved_names)
        self.assertIn("لغات برمجة — جافاسكربت", saved_names)
        self.assertNotIn("لغات برمجة", saved_names)
        self.assertNotIn("قواعد بيانات", saved_names)
        self.assertNotIn("قواعد بيانات — بوستجرس", saved_names)

        # عرض المهارات للمستخدم يعرض نص المهارة مع الخيار
        display_names = [item["display_name"] for item in self.profile.get_skills_with_matching_labels()]
        self.assertIn("لغات برمجة — بايثون", display_names)
        self.assertIn("لغات برمجة — جافاسكربت", display_names)

        # إضافة مهارة جديدة والعودة لشاشة المهارات تحفظ الخيارات السابقة محددة
        new_skill = Skill.objects.create(name="إدارة مشاريع", is_active=True)
        new_skill.specializations.add(self.spec)

        get_res = self.client.get(url)
        self.assertEqual(get_res.status_code, 200)
        selected_options = get_res.context["selected_options"]
        self.assertIn(self.opt_py.pk, selected_options)
        self.assertIn(self.opt_js.pk, selected_options)
        self.assertNotIn(self.opt_sql.pk, selected_options)


class SupportSettingsAndHelpTests(TestCase):
    def test_country_code_and_telegram_support_links(self):
        from accounts.models import PlatformSettings

        settings_obj = PlatformSettings.get_settings()
        settings_obj.support_country_code = "966"
        settings_obj.support_phone = "0501234567"
        settings_obj.support_whatsapp = "0501234567"
        settings_obj.support_telegram = "@mehnaty_support"
        settings_obj.save()

        self.assertEqual(settings_obj.clean_whatsapp_number, "966501234567")
        self.assertEqual(settings_obj.whatsapp_url, "https://wa.me/966501234567")
        self.assertEqual(settings_obj.telegram_url, "https://t.me/mehnaty_support")
        self.assertEqual(settings_obj.support_phone_display, "+966501234567")

        # رقم دولي يبدأ بـ + يتجاوز رمز الدولة الافتراضي
        settings_obj.support_whatsapp = "+971501112233"
        settings_obj.save()
        self.assertEqual(settings_obj.clean_whatsapp_number, "971501112233")

        res = self.client.get(reverse("accounts:help"))
        self.assertEqual(res.status_code, 200)
        self.assertContains(res, "https://wa.me/971501112233")
        self.assertContains(res, "https://t.me/mehnaty_support")


class SimplifiedRegistrationAndOnboardingFlowTests(TestCase):
    def setUp(self):
        from accounts.models import (
            College,
            InstitutionType,
            Profession,
            ProfessionCategory,
            ShopActivity,
            ShopActivityCategory,
            Skill,
            Specialization,
        )

        cache.clear()
        self.prof_cat = ProfessionCategory.objects.create(name="الحرف", is_active=True)
        self.prof = Profession.objects.create(name="كهربائي", category=self.prof_cat, is_active=True)
        self.college = College.objects.create(name="الهندسة", is_active=True)
        self.spec = Specialization.objects.create(name="برمجيات", college=self.college, is_active=True)
        self.skill = Skill.objects.create(name="تطوير الويب", is_active=True)
        self.skill.specializations.add(self.spec)
        self.skill.professions.add(self.prof)
        self.shop_cat = ShopActivityCategory.objects.create(name="خدمات", is_active=True)
        self.shop_act = ShopActivity.objects.create(name="صيانة", category=self.shop_cat, is_active=True)
        self.inst_type = InstitutionType.objects.create(name="معهد", is_active=True)

    def _dummy_image(self):
        from io import BytesIO
        from PIL import Image
        from django.core.files.uploadedfile import SimpleUploadedFile

        buf = BytesIO()
        Image.new("RGB", (20, 20), color="blue").save(buf, format="PNG")
        return SimpleUploadedFile("id.png", buf.getvalue(), content_type="image/png")

    @override_settings(
        STORAGES={
            "default": {"BACKEND": "django.core.files.storage.FileSystemStorage"},
            "staticfiles": {"BACKEND": "django.contrib.staticfiles.storage.StaticFilesStorage"},
        }
    )
    @patch("accounts.views.send_sms_otp", return_value=(True, "ok", None))
    def test_simplified_professional_registration_whatsapp_and_deferred_skills(self, *_):
        resp = self.client.post(
            reverse("accounts:register_professional"),
            {
                "worker_type": "professional",
                "full_name": "سالم علي",
                "gender": "male",
                "phone": "770001122",
                "has_separate_whatsapp": "",
                "email": "salem@example.com",
                "age": "26",
                "notes": "ملاحظة اختبارية",
                "profession_category": self.prof_cat.pk,
                "professions": [str(self.prof.pk)],
            },
        )
        self.assertRedirects(resp, reverse("accounts:verify_otp"), fetch_redirect_response=False)
        user = User.objects.get(username="770001122")
        self.assertEqual(user.whatsapp, "770001122")
        self.assertEqual(user.email, "salem@example.com")
        self.assertEqual(user.gender, "male")
        self.assertEqual(user.age, 26)
        self.assertFalse(user.profile_completed)
        # الباقة المجانية لا تبدأ قبل التوثيق
        self.assertFalse(user.is_trial_period_active())
        self.assertFalse(user.subscriptions.exists())

        # إعداد باقة مجانية افتراضية للمهنيين قبل الدخول
        free_plan = SubscriptionPlan.objects.create(
            name="باقة المهني المجانية",
            target_role=SubscriptionPlan.TargetRole.PROFESSIONAL,
            duration_days=30,
            price=0,
            is_free=True,
            job_requests_limit=2,
            direct_seek_limit=1,
            is_active=True,
        )
        ps = PlatformSettings.get_settings()
        ps.default_plan_professional = free_plan
        ps.save()

        # تسجيل الدخول قبل إكمال البيانات -> يتم التوثيق وتفعيل الباقة المجانية تلقائياً
        user.is_active = True
        user.set_password("pass123456")
        user.save()
        self.client.force_login(user)

        user.refresh_from_db()
        self.assertTrue(user.is_verified())
        self.assertIsNotNone(user.verified_at)
        self.assertTrue(user.subscriptions.filter(plan=free_plan, status=UserSubscription.Status.ACTIVE).exists())

        # زر أكمل بياناتك لا يظهر في لوحة التحكم، بل في شاشة الملف الشخصي
        dash = self.client.get(reverse("accounts:dashboard"))
        self.assertEqual(dash.status_code, 200)
        self.assertNotContains(dash, reverse("accounts:complete_profile"))
        self.assertTrue(dash.context["has_new_skills"])

        profile_resp = self.client.get(reverse("accounts:profile_detail", kwargs={"username": user.username}))
        self.assertEqual(profile_resp.status_code, 200)
        self.assertContains(profile_resp, reverse("accounts:complete_profile"))

        # يمكن الوصول للمهارات مباشرة بعد الدخول
        skills_resp = self.client.get(reverse("accounts:academic_onboarding_skills"))
        self.assertEqual(skills_resp.status_code, 200)

        # إكمال البيانات من شاشة الملف الشخصي
        comp_resp = self.client.post(
            reverse("accounts:complete_profile"),
            {
                "city": "إب",
                "district": "الظهار",
                "experience_years": "3",
                "id_image": self._dummy_image(),
            },
        )
        self.assertRedirects(
            comp_resp,
            reverse("accounts:profile_detail", kwargs={"username": user.username}),
            fetch_redirect_response=False,
        )
        user.refresh_from_db()
        self.assertTrue(user.profile_completed)
        self.assertEqual(user.city, "إب")
        # بعد رفع كامل البيانات يصبح الحساب قيد المراجعة والتوثيق وتظهر الرسالة
        self.assertTrue(user.is_pending_verification())
        dash_after = self.client.get(reverse("accounts:dashboard"))
        self.assertContains(dash_after, "حسابك قيد المراجعة")

        # بعد إكمال البيانات يختفي زر أكمل بياناتك من الملف الشخصي
        profile_resp2 = self.client.get(reverse("accounts:profile_detail", kwargs={"username": user.username}))
        self.assertNotContains(profile_resp2, reverse("accounts:complete_profile"))

        # لا يتم الاعتماد التلقائي عند الدخول طالما أنه أكمل بياناته وينتظر المراجعة
        self.client.logout()
        self.client.force_login(user)
        user.refresh_from_db()
        self.assertTrue(user.is_pending_verification())

    def test_mandatory_complete_profile_limits_from_admin_settings(self):
        from jobs.models import Job
        from .models import ShopProfile

        ps = PlatformSettings.get_settings()
        ps.free_mode_enabled = True
        ps.complete_profile_after_job_posts = 1
        ps.complete_profile_after_job_requests = 1
        ps.complete_profile_after_job_opens = 1
        ps.complete_profile_after_profile_opens = 1
        ps.save()

        shop_user = User.objects.create_user(
            username="771112233",
            phone="771112233",
            full_name="صاحب محل اختباري",
            password="pass123456",
            role=User.Roles.SHOP_OWNER,
            is_active=True,
        )
        ShopProfile.objects.create(user=shop_user, shop_name="محل النور", activity=self.shop_act)

        worker = User.objects.create_user(
            username="774445566",
            phone="774445566",
            full_name="عامل اختباري",
            password="pass123456",
            role=User.Roles.WORKER,
            is_active=True,
        )
        WorkerProfile.objects.create(
            user=worker,
            worker_type=WorkerProfile.WorkerType.PROFESSIONAL,
            profession=self.prof,
        )

        # 1) حد نشر الوظائف + فتح ملف شخص
        self.client.force_login(shop_user)
        # قبل بلوغ الحد لا يظهر زر إكمال البيانات في لوحة التحكم
        dash_before = self.client.get(reverse("accounts:dashboard"))
        self.assertNotContains(dash_before, reverse("accounts:complete_profile"))

        Job.objects.create(shop_owner=shop_user, title="وظيفة 1", activity=self.shop_act)
        # بعد بلوغ الحد يظهر زر إكمال البيانات في لوحة التحكم
        dash_after_limit = self.client.get(reverse("accounts:dashboard"))
        self.assertContains(dash_after_limit, reverse("accounts:complete_profile"))

        resp_post = self.client.get(reverse("jobs:job_create"))
        self.assertRedirects(resp_post, reverse("accounts:complete_profile"), fetch_redirect_response=False)

        # فتح ملف العامل الأول مسموح، الثاني يحوّل لإكمال البيانات
        w_prof_url = reverse("accounts:profile_detail", kwargs={"username": worker.username})
        self.assertEqual(self.client.get(w_prof_url).status_code, 200)
        worker2 = User.objects.create_user(
            username="774445577",
            phone="774445577",
            full_name="عامل ثان",
            password="pass123456",
            role=User.Roles.WORKER,
            is_active=True,
        )
        WorkerProfile.objects.create(user=worker2, worker_type=WorkerProfile.WorkerType.PROFESSIONAL, profession=self.prof)
        resp_prof2 = self.client.get(reverse("accounts:profile_detail", kwargs={"username": worker2.username}))
        self.assertRedirects(resp_prof2, reverse("accounts:complete_profile"), fetch_redirect_response=False)

        # 2) حد فتح الوظائف + طلب الوظائف للعامل
        self.client.force_login(worker)
        job1 = Job.objects.first()
        job2 = Job.objects.create(shop_owner=shop_user, title="وظيفة 2", activity=self.shop_act)
        self.assertEqual(self.client.get(reverse("jobs:job_detail", kwargs={"pk": job1.pk})).status_code, 200)
        resp_open2 = self.client.get(reverse("jobs:job_detail", kwargs={"pk": job2.pk}))
        self.assertRedirects(resp_open2, reverse("accounts:complete_profile"), fetch_redirect_response=False)

        from jobs.models import Application
        Application.objects.create(job=job1, worker=worker, message="طلب اختباري")
        resp_seek = self.client.get(reverse("jobs:seek_step1"))
        self.assertRedirects(resp_seek, reverse("accounts:complete_profile"), fetch_redirect_response=False)

    def test_pending_applicants_profile_filter_verified_screen_and_django_edit_btn(self):
        admin = User.objects.create_superuser(
            username="admin_tester",
            phone="770000001",
            password="adminPass123",
            full_name="مدير النظام",
        )
        u_done = User.objects.create_user(
            username="770000002",
            phone="770000002",
            full_name="متقدم رافع بياناته",
            password="pass123456",
            role=User.Roles.WORKER,
            profile_completed=True,
            verification_status=User.VerificationStatus.PENDING,
            is_active=True,
        )
        WorkerProfile.objects.create(user=u_done, worker_type=WorkerProfile.WorkerType.PROFESSIONAL, profession=self.prof)

        u_empty = User.objects.create_user(
            username="770000003",
            phone="770000003",
            full_name="موثق لم يرفع بياناته",
            password="pass123456",
            role=User.Roles.WORKER,
            profile_completed=False,
            verification_status=User.VerificationStatus.VERIFIED,
            is_active=True,
        )
        WorkerProfile.objects.create(user=u_empty, worker_type=WorkerProfile.WorkerType.PROFESSIONAL, profession=self.prof)

        self.client.force_login(admin)

        r_pending_completed = self.client.get(reverse("accounts:pending_applicants") + "?status=pending&profile=completed")
        self.assertEqual(r_pending_completed.status_code, 200)
        self.assertContains(r_pending_completed, u_done.full_name)
        self.assertContains(r_pending_completed, f"/supermehnaty/accounts/user/{u_done.id}/change/")
        self.assertNotContains(r_pending_completed, u_empty.full_name)

        r_verified_incomplete = self.client.get(reverse("accounts:pending_applicants") + "?status=verified&profile=incomplete")
        self.assertEqual(r_verified_incomplete.status_code, 200)
        self.assertContains(r_verified_incomplete, u_empty.full_name)
        self.assertNotContains(r_verified_incomplete, u_done.full_name)

    def test_dashboard_hides_skills_banner_when_no_skills_for_profession_or_spec(self):
        from .models import Profession

        empty_prof = Profession.objects.create(name="مهنة بدون مهارات", category=self.prof_cat, is_active=True)
        worker = User.objects.create_user(
            username="770009988",
            phone="770009988",
            full_name="عامل بدون مهارات",
            password="pass123456",
            role=User.Roles.WORKER,
            is_active=True,
        )
        WorkerProfile.objects.create(
            user=worker,
            worker_type=WorkerProfile.WorkerType.PROFESSIONAL,
            profession=empty_prof,
        )
        self.client.force_login(worker)
        dash = self.client.get(reverse("accounts:dashboard"))
        self.assertEqual(dash.status_code, 200)
        self.assertFalse(dash.context["has_new_skills"])
        self.assertNotContains(dash, reverse("accounts:academic_onboarding_skills"))

    @patch("accounts.views.send_sms_otp", return_value=(True, "ok", None))
    def test_separate_whatsapp_for_shop_and_institution(self, *_):
        resp_shop = self.client.post(
            reverse("accounts:register_shop"),
            {
                "full_name": "أحمد محمد",
                "gender": "male",
                "phone": "770003344",
                "has_separate_whatsapp": "on",
                "whatsapp": "733001122",
                "age": "35",
                "shop_name": "ورشة الأمل",
                "activity_category": self.shop_cat.pk,
                "activity": self.shop_act.pk,
            },
        )
        self.assertRedirects(resp_shop, reverse("accounts:verify_otp"), fetch_redirect_response=False)
        shop_user = User.objects.get(username="770003344")
        self.assertEqual(shop_user.whatsapp, "733001122")
        self.assertFalse(shop_user.profile_completed)

        resp_inst = self.client.post(
            reverse("accounts:register_institution"),
            {
                "full_name": "د. خالد",
                "gender": "male",
                "phone": "770005566",
                "has_separate_whatsapp": "",
                "institution_name": "معهد النور",
                "institution_type": self.inst_type.pk,
            },
        )
        self.assertRedirects(resp_inst, reverse("accounts:verify_otp"), fetch_redirect_response=False)
        inst_user = User.objects.get(username="770005566")
        self.assertEqual(inst_user.whatsapp, "770005566")
        self.assertFalse(inst_user.profile_completed)

    @patch("accounts.views.send_sms_otp", return_value=(True, "ok", None))
    def test_forgot_password_email_choice_and_fallback_to_phone(self, mock_sms):
        from django.core import mail

        user_with_email = User.objects.create_user(
            username="778889900",
            phone="778889900",
            email="user@example.com",
            password="oldPassword1",
            role=User.Roles.WORKER,
            is_active=True,
        )
        # الخطوة 1: إدخال الرقم يعرض خيار البريد أو الجوال
        r1 = self.client.post(reverse("accounts:forgot_password"), {"phone": "778889900"})
        self.assertEqual(r1.status_code, 200)
        self.assertTrue(r1.context["show_channel_choice"])

        # الخطوة 2: اختيار البريد الإلكتروني يرسل الرمز إلى البريد
        r2 = self.client.post(
            reverse("accounts:forgot_password"),
            {"phone": "778889900", "choose_channel": "1", "delivery_method": "email"},
        )
        self.assertRedirects(r2, reverse("accounts:verify_otp"), fetch_redirect_response=False)
        self.assertEqual(len(mail.outbox), 1)
        self.assertEqual(mail.outbox[0].to, ["user@example.com"])
        user_with_email.refresh_from_db()
        self.assertIn(user_with_email.pending_otp_code, mail.outbox[0].body)

        # مستخدم بدون بريد يستخدم الرقم مباشرة
        User.objects.create_user(
            username="778889911",
            phone="778889911",
            email="",
            password="oldPassword1",
            role=User.Roles.WORKER,
            is_active=True,
        )
        r3 = self.client.post(reverse("accounts:forgot_password"), {"phone": "778889911"})
        self.assertRedirects(r3, reverse("accounts:verify_otp"), fetch_redirect_response=False)
        self.assertTrue(mock_sms.called)

    def test_unverified_existing_phone_resumes_otp_with_message(self):
        pending = User.objects.create_user(
            username="770099887",
            phone="770099887",
            role=User.Roles.WORKER,
            is_active=False,
        )
        now = timezone.now()
        pending.pending_otp_code = "4321"
        pending.pending_otp_purpose = "register"
        pending.pending_otp_issued_at = now
        pending.pending_otp_expires_at = now + timedelta(minutes=10)
        pending.auth_progress_step = User.AuthProgressStep.VERIFY_OTP
        pending.save()

        resp = self.client.post(
            reverse("accounts:register_professional"),
            {
                "worker_type": "professional",
                "full_name": "سالم علي",
                "gender": "male",
                "phone": "770099887",
                "has_separate_whatsapp": "",
                "profession_category": self.prof_cat.pk,
                "professions": [str(self.prof.pk)],
            },
            follow=True,
        )
        self.assertEqual(resp.redirect_chain[0][0], reverse("accounts:verify_otp"))
        print("DEBUG", resp.status_code, resp.wsgi_request.path, resp.content[:800])
        self.assertContains(resp, "لديك حساب غير موثّق بهذا الرقم")
        self.assertEqual(User.objects.filter(phone="770099887").count(), 1)

    def test_verified_existing_phone_stays_rejected_on_form(self):
        User.objects.create_user(
            username="770088776",
            phone="770088776",
            role=User.Roles.SHOP_OWNER,
            is_active=True,
        )
        resp = self.client.post(
            reverse("accounts:register_shop"),
            {
                "full_name": "أحمد محمد",
                "gender": "male",
                "phone": "770088776",
                "has_separate_whatsapp": "",
                "shop_name": "ورشة الأمل",
                "activity_category": self.shop_cat.pk,
                "activity": self.shop_act.pk,
            },
        )
        self.assertEqual(resp.status_code, 200)
        self.assertContains(resp, "هذا الرقم مسجل مسبقاً")
        self.assertEqual(User.objects.filter(phone="770088776").count(), 1)

    @override_settings(GOOGLE_SCRIPT_EMAIL_URL="")
    @patch("accounts.views.send_sms_otp")
    def test_register_with_email_channel_sends_email_otp_and_shows_email_verify_screen(self, mock_sms):
        from django.core import mail

        resp = self.client.post(
            reverse("accounts:register_professional"),
            {
                "worker_type": "professional",
                "full_name": "خالد سعيد",
                "gender": "male",
                "phone": "770077665",
                "has_separate_whatsapp": "",
                "email": "khaled@example.com",
                "otp_channel": "email",
                "profession_category": self.prof_cat.pk,
                "professions": [str(self.prof.pk)],
            },
            follow=True,
        )
        self.assertEqual(resp.redirect_chain[0][0], reverse("accounts:verify_otp"))
        mock_sms.assert_not_called()
        self.assertEqual(self.client.session.get("otp_delivery_method"), "email")
        self.assertEqual(len(mail.outbox), 1)
        self.assertIn("تأكيد حسابك", mail.outbox[0].subject)
        self.assertContains(resp, "تأكيد البريد الإلكتروني")

    def test_register_pages_include_channel_modal_and_no_optional_word_on_email(self):
        for url_name in ("accounts:register_professional", "accounts:register_shop", "accounts:register_institution"):
            resp = self.client.get(reverse(url_name))
            self.assertEqual(resp.status_code, 200)
            html = resp.content.decode("utf-8")
            self.assertIn("otpChannelModal", html)
            self.assertIn("الكود يصل مباشرة", html)
            self.assertIn("يتأخر الكود", html)
            self.assertNotIn("البريد الإلكتروني (اختياري)", html)


class AdminUnifiedSubscriptionsViewTests(TestCase):
    def setUp(self):
        cache.clear()
        self.staff = User.objects.create_user(
            username="admin_sub_tester",
            phone="770999000",
            password="admin-pass-123",
            role=User.Roles.WORKER,
            is_staff=True,
            is_superuser=True,
            is_active=True,
        )
        self.pro_user = User.objects.create_user(
            username="771000001",
            phone="771000001",
            password="pass-123",
            role=User.Roles.WORKER,
            full_name="مهني واحد",
            is_active=True,
        )
        WorkerProfile.objects.create(user=self.pro_user, worker_type=WorkerProfile.WorkerType.PROFESSIONAL)

        self.acad_user = User.objects.create_user(
            username="771000002",
            phone="771000002",
            password="pass-123",
            role=User.Roles.WORKER,
            full_name="أكاديمي واحد",
            is_active=True,
        )
        WorkerProfile.objects.create(user=self.acad_user, worker_type=WorkerProfile.WorkerType.ACADEMIC)

        self.shop_user = User.objects.create_user(
            username="771000003",
            phone="771000003",
            password="pass-123",
            role=User.Roles.SHOP_OWNER,
            full_name="صاحب محل واحد",
            is_active=True,
        )
        ShopProfile.objects.create(user=self.shop_user, shop_name="محل النور")

        self.inst_user = User.objects.create_user(
            username="771000004",
            phone="771000004",
            password="pass-123",
            role=User.Roles.INSTITUTION,
            full_name="مؤسسة واحدة",
            is_active=True,
        )

        self.pro_plan = SubscriptionPlan.objects.create(
            name="باقة مهنيين خاصة",
            target_role=SubscriptionPlan.TargetRole.PROFESSIONAL,
            duration_days=30,
            price=2000,
            is_active=True,
        )
        self.acad_plan = SubscriptionPlan.objects.create(
            name="باقة أكاديميين خاصة",
            target_role=SubscriptionPlan.TargetRole.ACADEMIC,
            duration_days=30,
            price=2500,
            is_active=True,
        )
        self.shop_plan = SubscriptionPlan.objects.create(
            name="باقة محلات خاصة",
            target_role=SubscriptionPlan.TargetRole.SHOP_OWNER,
            duration_days=30,
            price=5000,
            is_active=True,
        )
        self.inst_plan = SubscriptionPlan.objects.create(
            name="باقة مؤسسات خاصة",
            target_role=SubscriptionPlan.TargetRole.INSTITUTION,
            duration_days=30,
            price=8000,
            is_active=True,
        )

    def tearDown(self):
        cache.clear()
        super().tearDown()

    def test_separate_subscription_admins_are_unregistered(self):
        from django.contrib import admin
        from accounts.models import (
            AcademicWorkerSubscription,
            CraftWorkerSubscription,
            InstitutionSubscription,
            ShopSubscription,
        )

        for model in (
            UserSubscription,
            CraftWorkerSubscription,
            AcademicWorkerSubscription,
            ShopSubscription,
            InstitutionSubscription,
        ):
            self.assertNotIn(model, admin.site._registry)

    def test_filters_counters_role_scoped_plans_and_granting(self):
        self.client.force_login(self.staff)
        url = reverse("admin_subscriptions")

        resp = self.client.get(url)
        self.assertEqual(resp.status_code, 200)
        self.assertEqual(resp.context["counts"]["all"], 4)
        self.assertEqual(resp.context["counts"]["professional"], 1)
        self.assertEqual(resp.context["counts"]["academic"], 1)
        self.assertEqual(resp.context["counts"]["shop_owner"], 1)
        self.assertEqual(resp.context["counts"]["institution"], 1)

        # كل صف يحتوي على باقات فئته فقط
        rows_by_uid = {r["user"].id: r for r in resp.context["rows"]}
        self.assertEqual([p.id for p in rows_by_uid[self.pro_user.id]["plans"]], [self.pro_plan.id])
        self.assertEqual([p.id for p in rows_by_uid[self.acad_user.id]["plans"]], [self.acad_plan.id])
        self.assertEqual([p.id for p in rows_by_uid[self.shop_user.id]["plans"]], [self.shop_plan.id])
        self.assertEqual([p.id for p in rows_by_uid[self.inst_user.id]["plans"]], [self.inst_plan.id])

        # فلتر الفئة
        resp_acad = self.client.get(url, {"category": "academic"})
        self.assertEqual(resp_acad.context["filtered_count"], 1)
        self.assertEqual(resp_acad.context["rows"][0]["user"].id, self.acad_user.id)

        # منح باقة صحيحة للمهني
        grant_resp = self.client.post(
            url,
            {
                "action": "grant_plan",
                "user_id": self.pro_user.id,
                "plan_id": self.pro_plan.id,
                "next": url,
            },
            follow=True,
        )
        self.assertEqual(grant_resp.status_code, 200)
        self.pro_user.refresh_from_db()
        self.assertTrue(self.pro_user.is_subscribed)
        self.assertTrue(
            UserSubscription.objects.filter(
                user=self.pro_user, plan=self.pro_plan, status=UserSubscription.Status.ACTIVE
            ).exists()
        )

        # منع منح باقة محلات لمهني
        bad_resp = self.client.post(
            url,
            {
                "action": "grant_plan",
                "user_id": self.pro_user.id,
                "plan_id": self.shop_plan.id,
                "next": url,
            },
            follow=True,
        )
        self.assertEqual(bad_resp.status_code, 200)
        self.assertFalse(
            UserSubscription.objects.filter(
                user=self.pro_user, plan=self.shop_plan, status=UserSubscription.Status.ACTIVE
            ).exists()
        )

        # إلغاء الاشتراك
        cancel_resp = self.client.post(
            url,
            {
                "action": "cancel_sub",
                "user_id": self.pro_user.id,
                "next": url,
            },
            follow=True,
        )
        self.assertEqual(cancel_resp.status_code, 200)
        self.pro_user.refresh_from_db()
        self.assertFalse(self.pro_user.is_subscribed)


class SubscriptionReferralCounterTests(TestCase):
    def setUp(self):
        self.settings_obj = PlatformSettings.get_settings()
        self.settings_obj.referral_banner_enabled = True
        self.settings_obj.referral_banner_text = "ادعُ أصدقاءك لتحصل على باقة"
        self.settings_obj.referral_reward_target = 2
        self.settings_obj.save()

        self.referrer = User.objects.create_user(
            username="779100001",
            phone="779100001",
            password="test-pass-123",
            role=User.Roles.WORKER,
            full_name="ناشر تجريبي",
            is_active=True,
            onboarding_completed=True,
            verification_status=User.VerificationStatus.VERIFIED,
        )
        WorkerProfile.objects.create(user=self.referrer, worker_type=WorkerProfile.WorkerType.PROFESSIONAL)

    def test_referral_counter_in_subscription_plans_without_auto_grant(self):
        from .models import ReferralRecord

        for idx in range(2):
            u = User.objects.create_user(
                username=f"77920000{idx}",
                phone=f"77920000{idx}",
                password="test-pass-123",
                role=User.Roles.WORKER,
                full_name=f"مسجل {idx}",
                is_active=True,
            )
            ReferralRecord.objects.create(
                referrer_phone=self.referrer.phone,
                referrer_name=self.referrer.full_name,
                referred_user=u,
                is_counter_reset=False,
            )

        prev_u = User.objects.create_user(
            username="779200099",
            phone="779200099",
            password="test-pass-123",
            role=User.Roles.WORKER,
            full_name="مسجل سابق",
            is_active=True,
        )
        ReferralRecord.objects.create(
            referrer_phone=self.referrer.phone,
            referrer_name=self.referrer.full_name,
            referred_user=prev_u,
            is_counter_reset=True,
        )

        self.client.force_login(self.referrer)
        resp = self.client.get(reverse("jobs:subscription_plans"))
        self.assertEqual(resp.status_code, 200)
        self.assertEqual(resp.context["referral_active_count"], 2)
        self.assertContains(resp, 'data-referral-active-count>2<')
        self.assertNotContains(resp, '(مُحتسب سابقاً:')
        # لا يتم منح أي باقة اشتراك تلقائياً عند التوثيق أو الدخول أو اكتمال العدد — المنح يتم يدوياً من الإدارة فقط
        self.assertIsNone(self.referrer.get_active_subscription())
        self.assertFalse(self.referrer.subscriptions.exists())

    def test_no_auto_plan_or_verification_on_login(self):
        from .models import SubscriptionPlan

        default_plan = SubscriptionPlan.objects.create(
            name="باقة افتراضية",
            target_role=SubscriptionPlan.TargetRole.PROFESSIONAL,
            price=0,
            is_free=True,
            duration_days=7,
            is_active=True,
        )
        self.settings_obj.default_plan_professional = default_plan
        self.settings_obj.save()

        new_user = User.objects.create_user(
            username="779300001",
            phone="779300001",
            password="test-pass-123",
            role=User.Roles.WORKER,
            full_name="مستخدم جديد",
            is_active=True,
        )
        WorkerProfile.objects.create(user=new_user, worker_type=WorkerProfile.WorkerType.PROFESSIONAL)

        self.client.force_login(new_user)
        new_user.refresh_from_db()
        self.assertEqual(new_user.verification_status, User.VerificationStatus.PENDING)
        self.assertFalse(new_user.is_verified())
        self.assertIsNotNone(new_user.get_active_subscription())
        cache.clear()

    def test_admin_pending_verification_only_shows_profile_completed_users(self):
        from django.contrib.admin.sites import AdminSite
        from django.test import RequestFactory
        from .admin import PendingVerificationUserAdmin
        from .models import PendingVerificationUser

        admin_user = User.objects.create_superuser(
            username="admin_pending_filter",
            phone="779400001",
            password="adminPass123",
            full_name="مدير",
        )
        u_completed = User.objects.create_user(
            username="779400002",
            phone="779400002",
            password="pass123456",
            full_name="مكمل بياناته",
            role=User.Roles.SHOP_OWNER,
            verification_status=User.VerificationStatus.PENDING,
            profile_completed=True,
            is_active=True,
        )
        u_incomplete = User.objects.create_user(
            username="779400003",
            phone="779400003",
            password="pass123456",
            full_name="مسجل فقط بدون رفع بيانات",
            role=User.Roles.SHOP_OWNER,
            verification_status=User.VerificationStatus.PENDING,
            profile_completed=False,
            is_active=True,
        )

        # 1. بروكسي مركز التوثيق في Django Admin
        pks = list(PendingVerificationUser.objects.values_list("pk", flat=True))
        self.assertIn(u_completed.pk, pks)
        self.assertNotIn(u_incomplete.pk, pks)

        req = RequestFactory().get("/supermehnaty/accounts/pendingverificationuser/")
        req.user = admin_user
        ma = PendingVerificationUserAdmin(PendingVerificationUser, AdminSite())
        qs_pks = list(ma.get_queryset(req).values_list("pk", flat=True))
        self.assertIn(u_completed.pk, qs_pks)
        self.assertNotIn(u_incomplete.pk, qs_pks)

        # 2. شاشة pending_applicants الافتراضية (status=pending)
        self.client.force_login(admin_user)
        resp = self.client.get(reverse("accounts:pending_applicants"))
        self.assertEqual(resp.status_code, 200)
        self.assertContains(resp, u_completed.full_name)
        self.assertNotContains(resp, u_incomplete.full_name)

        # 3. تنبيه لوحة الإدارة (admin_dashboard) يحسب فقط من أكملوا ورفعوا بياناتهم
        dash_resp = self.client.get(reverse("admin_dashboard"))
        self.assertEqual(dash_resp.status_code, 200)
        self.assertEqual(dash_resp.context["pending_verifications"], 1)
        self.assertContains(dash_resp, "يوجد 1 حساب بانتظار المراجعة والتوثيق!")

        u_completed.mark_verified()
        dash_resp_after = self.client.get(reverse("admin_dashboard"))
        self.assertEqual(dash_resp_after.status_code, 200)
        self.assertEqual(dash_resp_after.context["pending_verifications"], 0)
        self.assertNotContains(dash_resp_after, "مراجعة الحسابات المعلقة")


class OnboardingPromptAndImmediateFreePlanTests(TestCase):
    def setUp(self):
        cache.clear()
        from .models import (
            College,
            InstitutionType,
            PlatformSettings,
            Profession,
            ProfessionCategory,
            ShopActivity,
            ShopActivityCategory,
            Skill,
            Specialization,
            SubscriptionPlan,
        )
        self.prof_cat = ProfessionCategory.objects.create(name="مهن اختبارية", is_active=True)
        self.prof = Profession.objects.create(name="كهربائي", category=self.prof_cat, is_active=True)
        self.skill = Skill.objects.create(name="تمديدات منزلية", is_active=True)
        self.skill.professions.add(self.prof)

        self.college = College.objects.create(name="كلية الهندسة", is_active=True)
        self.spec = Specialization.objects.create(name="هندسة مدنية", college=self.college, is_active=True)
        self.acad_skill = Skill.objects.create(name="تحليل إنشائي", is_active=True)
        self.acad_skill.specializations.add(self.spec)

        self.shop_cat = ShopActivityCategory.objects.create(name="خدمات", is_active=True)
        self.shop_act = ShopActivity.objects.create(name="صيانة", category=self.shop_cat, is_active=True)
        self.inst_type = InstitutionType.objects.create(name="معهد", is_active=True)

        self.free_pro = SubscriptionPlan.objects.create(
            name="باقة المهني المجانية",
            target_role=SubscriptionPlan.TargetRole.PROFESSIONAL,
            duration_days=14,
            price=0,
            is_free=True,
            job_requests_limit=2,
            direct_seek_limit=1,
            is_active=True,
        )
        self.free_shop = SubscriptionPlan.objects.create(
            name="باقة المحل المجانية",
            target_role=SubscriptionPlan.TargetRole.SHOP_OWNER,
            duration_days=14,
            price=0,
            is_free=True,
            job_posts_limit=2,
            applicant_unlocks_limit=2,
            is_active=True,
        )
        self.free_inst = SubscriptionPlan.objects.create(
            name="باقة المؤسسة المجانية",
            target_role=SubscriptionPlan.TargetRole.INSTITUTION,
            duration_days=14,
            price=0,
            is_free=True,
            job_posts_limit=2,
            applicant_unlocks_limit=2,
            is_active=True,
        )
        self.paid_pro = SubscriptionPlan.objects.create(
            name="باقة المهني المدفوعة",
            target_role=SubscriptionPlan.TargetRole.PROFESSIONAL,
            duration_days=30,
            price=5000,
            is_free=False,
            job_requests_limit=10,
            direct_seek_limit=5,
            is_active=True,
        )

    def tearDown(self):
        cache.clear()
        super().tearDown()

    def test_academic_and_professional_onboarding_card_hides_after_first_open_or_skip(self):
        # 1) أكاديمي: تظهر البطاقة ثم تختفي بمجرد فتح شاشة المهن والمهارات أو الضغط على تخطي
        acad = User.objects.create_user(
            username="779500001",
            phone="779500001",
            password="pass123456",
            role=User.Roles.WORKER,
            full_name="أكاديمي جديد",
            is_active=True,
            verification_status=User.VerificationStatus.VERIFIED,
        )
        acad_profile = WorkerProfile.objects.create(
            user=acad,
            worker_type=WorkerProfile.WorkerType.ACADEMIC,
            spec_main=self.spec,
        )
        self.client.force_login(acad)
        dash1 = self.client.get(reverse("accounts:dashboard"))
        self.assertTrue(dash1.context["needs_academic_professions"])

        # فتح شاشة المهن والمهارات ثم تخطي
        skip_resp = self.client.get(reverse("accounts:academic_onboarding") + "?skip=1")
        self.assertRedirects(skip_resp, reverse("accounts:dashboard"), fetch_redirect_response=False)
        acad_profile.refresh_from_db()
        self.assertTrue(acad_profile.onboarding_skills_prompt_dismissed)

        dash2 = self.client.get(reverse("accounts:dashboard"))
        self.assertFalse(dash2.context["needs_academic_professions"])
        self.assertFalse(dash2.context["has_new_skills"])

        # 2) مهني: تظهر البطاقة ثم تختفي بمجرد فتح شاشة المهارات لمرة واحدة
        pro = User.objects.create_user(
            username="779500002",
            phone="779500002",
            password="pass123456",
            role=User.Roles.WORKER,
            full_name="مهني جديد",
            is_active=True,
            verification_status=User.VerificationStatus.VERIFIED,
        )
        pro_profile = WorkerProfile.objects.create(
            user=pro,
            worker_type=WorkerProfile.WorkerType.PROFESSIONAL,
            profession=self.prof,
        )
        self.client.force_login(pro)
        pro_dash1 = self.client.get(reverse("accounts:dashboard"))
        self.assertTrue(pro_dash1.context["has_new_skills"])

        # فتح شاشة المهارات فقط (بدون حفظ) يُخفي البطاقة من لوحة التحكم
        skills_get = self.client.get(reverse("accounts:academic_onboarding_skills"))
        self.assertEqual(skills_get.status_code, 200)
        pro_profile.refresh_from_db()
        self.assertTrue(pro_profile.onboarding_skills_prompt_dismissed)

        pro_dash2 = self.client.get(reverse("accounts:dashboard"))
        self.assertFalse(pro_dash2.context["has_new_skills"])

    @patch("accounts.views.views_auth.send_sms_otp", return_value=(True, "ok", None))
    def test_free_plan_granted_immediately_on_registration_when_free_mode_off(self, *_):
        from .models import PlatformSettings, UserSubscription
        ps = PlatformSettings.get_settings()
        ps.free_mode_enabled = False
        ps.default_plan_professional = self.free_pro
        ps.default_plan_shop = self.free_shop
        ps.default_plan_institution = self.free_inst
        ps.save()

        # تسجيل مهني: يحصل على الباقة المجانية فوراً قبل التوثيق وقبل تفعيل OTP
        resp = self.client.post(
            reverse("accounts:register_professional"),
            {
                "worker_type": "professional",
                "full_name": "مهني فوري",
                "gender": "male",
                "phone": "779600001",
                "profession_category": self.prof_cat.pk,
                "professions": [str(self.prof.pk)],
            },
        )
        self.assertEqual(resp.status_code, 302)
        u_pro = User.objects.get(username="779600001")
        self.assertEqual(u_pro.verification_status, User.VerificationStatus.PENDING)
        self.assertTrue(u_pro.free_plan_granted)
        self.assertFalse(u_pro.registered_in_free_mode)
        self.assertTrue(u_pro.subscriptions.filter(plan=self.free_pro, status=UserSubscription.Status.ACTIVE).exists())
        # لا تُمنح مرة ثانية
        self.assertIsNone(u_pro.apply_default_plan("professional"))
        self.assertEqual(u_pro.subscriptions.count(), 1)

        # بعد انتهاء مدة الباقة المجانية تختفي من الحساب وقائمة الباقات
        sub = u_pro.subscriptions.first()
        sub.end_date = timezone.now() - timedelta(hours=1)
        sub.save()
        u_pro.is_active = True
        u_pro.save()
        self.client.force_login(u_pro)
        plans_resp = self.client.get(reverse("jobs:subscription_plans"))
        self.assertEqual(plans_resp.status_code, 200)
        plan_ids = [p.id for p in plans_resp.context["worker_plans"]]
        self.assertNotIn(self.free_pro.id, plan_ids)
        self.assertIn(self.paid_pro.id, plan_ids)
        self.assertFalse(plans_resp.context["subscription_info"]["is_active"])

        # تسجيل محل ومؤسسة: يحصلان على الباقة المجانية فوراً
        self.client.logout()
        self.client.post(
            reverse("accounts:register_shop"),
            {
                "full_name": "صاحب محل فوري",
                "gender": "male",
                "phone": "779600002",
                "age": "35",
                "city": "إب",
                "address": "شارع تعز",
                "shop_name": "محل فوري",
                "activity_category": self.shop_cat.pk,
                "activity": self.shop_act.pk,
            },
        )
        u_shop = User.objects.get(username="779600002")
        self.assertTrue(u_shop.subscriptions.filter(plan=self.free_shop, status=UserSubscription.Status.ACTIVE).exists())

        self.client.post(
            reverse("accounts:register_institution"),
            {
                "full_name": "مدير مؤسسة",
                "gender": "male",
                "phone": "779600003",
                "age": "40",
                "city": "إب",
                "address": "شارع الجامعة",
                "institution_name": "معهد فوري",
                "institution_type": self.inst_type.pk,
            },
        )
        u_inst = User.objects.get(username="779600003")
        self.assertTrue(u_inst.subscriptions.filter(plan=self.free_inst, status=UserSubscription.Status.ACTIVE).exists())

    @patch("accounts.views.views_auth.send_sms_otp", return_value=(True, "ok", None))
    def test_free_plan_hidden_and_not_granted_when_free_mode_enabled(self, *_):
        from .models import PlatformSettings
        ps = PlatformSettings.get_settings()
        ps.free_mode_enabled = True
        ps.free_mode_expires_at = None
        ps.default_plan_professional = self.free_pro
        ps.save()

        resp = self.client.post(
            reverse("accounts:register_professional"),
            {
                "worker_type": "professional",
                "full_name": "مهني في الوضع المجاني",
                "gender": "male",
                "phone": "779600004",
                "profession_category": self.prof_cat.pk,
                "professions": [str(self.prof.pk)],
            },
        )
        self.assertEqual(resp.status_code, 302)
        u = User.objects.get(username="779600004")
        self.assertFalse(u.subscriptions.exists())
        self.assertFalse(u.free_plan_granted)
        self.assertTrue(u.registered_in_free_mode)

        # الزائر غير المسجل والمستخدم المسجل لا يريان الباقة المجانية عند تفعيل الوضع المجاني
        anon_plans = self.client.get(reverse("jobs:subscription_plans"))
        self.assertNotIn(self.free_pro.id, [p.id for p in anon_plans.context["worker_plans"]])

        u.is_active = True
        u.save()
        self.client.force_login(u)
        auth_plans = self.client.get(reverse("jobs:subscription_plans"))
        self.assertNotIn(self.free_pro.id, [p.id for p in auth_plans.context["worker_plans"]])
        self.assertTrue(auth_plans.context["subscription_info"]["is_free_mode"])

        # حتى لو تم إيقاف الوضع المجاني لاحقاً، من فتح حسابه في الوضع المجاني لا يحصل على الباقة المجانية ولا يراها
        ps.free_mode_enabled = False
        ps.save()
        auth_plans_after = self.client.get(reverse("jobs:subscription_plans"))
        self.assertFalse(u.subscriptions.exists())
        self.assertNotIn(self.free_pro.id, [p.id for p in auth_plans_after.context["worker_plans"]])


class RegistrationEditFlowTests(TestCase):
    def setUp(self):
        from .models import Profession, ProfessionCategory

        self.cat = ProfessionCategory.objects.create(name="مهن البناء", is_active=True)
        self.prof = Profession.objects.create(name="بناء", category=self.cat, is_active=True)

    @patch("accounts.views.views_auth.get_gateway_sim_info", return_value={"sim_number": "771511800", "online": True})
    @patch("accounts.views.views_auth.get_phone_lockout_status", return_value={"is_locked": False, "is_permanent": False, "remaining_seconds": 0, "tier": 0, "failed_attempts": 0, "attempts_left": 5, "total_failed": 0, "tier_label": ""})
    @patch("accounts.views.views_auth.send_sms_otp", return_value=(True, "ok", None))
    def test_verify_otp_edit_data_returns_to_registration_with_saved_data_and_updates_user(self, *_):
        resp = self.client.post(
            reverse("accounts:register_professional"),
            {
                "worker_type": "professional",
                "full_name": "الاسم الأول",
                "gender": "male",
                "phone": "779700001",
                "profession_category": self.cat.pk,
                "professions": [str(self.prof.pk)],
            },
        )
        self.assertRedirects(resp, reverse("accounts:verify_otp"), fetch_redirect_response=False)

        # شاشة التحقق تعرض زر تعديل البيانات
        verify_resp = self.client.get(reverse("accounts:verify_otp"))
        self.assertEqual(verify_resp.status_code, 200)
        self.assertContains(verify_resp, "تعديل البيانات")
        edit_url = f"{reverse('accounts:register_professional')}?edit=1"
        self.assertContains(verify_resp, edit_url)

        # فتح شاشة التسجيل للتعديل يعرض البيانات المحفوظة مسبقاً
        edit_get = self.client.get(edit_url)
        self.assertEqual(edit_get.status_code, 200)
        self.assertContains(edit_get, "الاسم الأول")
        self.assertContains(edit_get, "779700001")

        # حفظ التعديل يحدث نفس المستخدم بدون إنشاء حساب مكرر
        edit_post = self.client.post(
            reverse("accounts:register_professional"),
            {
                "worker_type": "professional",
                "is_editing_registration": "1",
                "full_name": "الاسم المعدل",
                "gender": "male",
                "phone": "779700001",
                "profession_category": self.cat.pk,
                "professions": [str(self.prof.pk)],
            },
        )
        self.assertRedirects(edit_post, reverse("accounts:verify_otp"), fetch_redirect_response=False)
        self.assertEqual(User.objects.filter(phone="779700001").count(), 1)
        u = User.objects.get(phone="779700001")
        self.assertEqual(u.full_name, "الاسم المعدل")

    @override_settings(GOOGLE_SCRIPT_EMAIL_URL="", EMAIL_BACKEND="django.core.mail.backends.locmem.EmailBackend")
    @patch("accounts.views.views_auth.get_gateway_sim_info", return_value={"sim_number": "771511800", "online": True})
    @patch("accounts.views.views_auth.get_phone_lockout_status", return_value={"is_locked": False, "is_permanent": False, "remaining_seconds": 0, "tier": 0, "failed_attempts": 0, "attempts_left": 5, "total_failed": 0, "tier_label": ""})
    @patch("accounts.views.views_auth.send_sms_otp", return_value=(True, "ok", None))
    def test_edit_registration_switches_channel_email_to_phone_and_phone_to_email(self, mock_sms, *_):
        from django.core import mail

        # 1) التسجيل عبر البريد الإلكتروني
        resp = self.client.post(
            reverse("accounts:register_professional"),
            {
                "worker_type": "professional",
                "full_name": "سالم",
                "gender": "male",
                "phone": "779700002",
                "email": "salem@example.com",
                "otp_channel": "email",
                "profession_category": self.cat.pk,
                "professions": [str(self.prof.pk)],
            },
        )
        self.assertRedirects(resp, reverse("accounts:verify_otp"), fetch_redirect_response=False)
        u = User.objects.get(phone="779700002")
        self.assertEqual(u.otp_delivery_method, User.OtpDeliveryMethod.EMAIL)
        self.assertEqual(self.client.session.get("otp_delivery_method"), "email")
        self.assertEqual(len(mail.outbox), 1)
        mock_sms.assert_not_called()

        # 2) تعديل البيانات واختيار التحقق عبر الرقم بدلاً من البريد
        self.client.get(f"{reverse('accounts:register_professional')}?edit=1")
        edit_to_phone = self.client.post(
            reverse("accounts:register_professional"),
            {
                "worker_type": "professional",
                "is_editing_registration": "1",
                "full_name": "سالم",
                "gender": "male",
                "phone": "779700002",
                "email": "salem@example.com",
                "otp_channel": "phone",
                "profession_category": self.cat.pk,
                "professions": [str(self.prof.pk)],
            },
        )
        self.assertRedirects(edit_to_phone, reverse("accounts:verify_otp"), fetch_redirect_response=False)
        u.refresh_from_db()
        self.assertEqual(u.otp_delivery_method, User.OtpDeliveryMethod.PHONE)
        self.assertEqual(self.client.session.get("otp_delivery_method"), "phone")
        mock_sms.assert_called_once()
        verify_phone_resp = self.client.get(reverse("accounts:verify_otp"))
        self.assertEqual(verify_phone_resp.context["delivery_method"], "phone")

        # 3) تعديل البيانات مجدداً واختيار التحقق عبر البريد بدلاً من الرقم
        self.client.get(f"{reverse('accounts:register_professional')}?edit=1")
        edit_to_email = self.client.post(
            reverse("accounts:register_professional"),
            {
                "worker_type": "professional",
                "is_editing_registration": "1",
                "full_name": "سالم",
                "gender": "male",
                "phone": "779700002",
                "email": "salem.new@example.com",
                "otp_channel": "email",
                "profession_category": self.cat.pk,
                "professions": [str(self.prof.pk)],
            },
        )
        self.assertRedirects(edit_to_email, reverse("accounts:verify_otp"), fetch_redirect_response=False)
        u.refresh_from_db()
        self.assertEqual(u.otp_delivery_method, User.OtpDeliveryMethod.EMAIL)
        self.assertEqual(self.client.session.get("otp_delivery_method"), "email")
        self.assertEqual(len(mail.outbox), 2)
        self.assertEqual(mail.outbox[1].to, ["salem.new@example.com"])
        verify_email_resp = self.client.get(reverse("accounts:verify_otp"))
        self.assertEqual(verify_email_resp.context["delivery_method"], "email")


class SecurityFixesTests(TestCase):
    def setUp(self):
        cache.clear()
        self.worker = User.objects.create_user(
            username="770111222",
            phone="770111222",
            full_name="عامل اختبار",
            password="pass123456",
            role=User.Roles.WORKER,
            verification_status=User.VerificationStatus.PENDING,
            is_active=True,
        )
        self.shop_user = User.objects.create_user(
            username="770333444",
            phone="770333444",
            full_name="صاحب محل اختبار",
            password="pass123456",
            role=User.Roles.SHOP_OWNER,
            verification_status=User.VerificationStatus.PENDING,
            is_active=True,
        )

    def test_pending_applicants_and_review_require_staff(self):
        User.objects.filter(pk=self.worker.pk).update(verification_status=User.VerificationStatus.PENDING)
        self.worker.refresh_from_db()
        self.assertEqual(self.worker.verification_status, User.VerificationStatus.PENDING)

        self.client.force_login(self.shop_user)
        r_list = self.client.get(reverse("accounts:pending_applicants"))
        self.assertEqual(r_list.status_code, 302)
        self.assertIn("login", r_list.url)

        r_review = self.client.post(
            reverse("accounts:review_applicant", args=[self.worker.pk]),
            {"action": "approve"},
        )
        self.assertEqual(r_review.status_code, 302)
        self.assertIn("login", r_review.url)
        self.worker.refresh_from_db()
        self.assertEqual(self.worker.verification_status, User.VerificationStatus.PENDING)

    def test_shop_profile_serializer_excludes_sensitive_fields(self):
        from .models import ShopProfile
        from .serializers import ShopProfileSerializer

        sp = ShopProfile.objects.create(
            user=self.shop_user,
            shop_name="متجر الأمان",
            commercial_reg_no="CR-99999",
            id_image="shop_ids/secret.webp",
        )
        data = ShopProfileSerializer(sp).data
        self.assertNotIn("id_image", data)
        self.assertNotIn("commercial_reg_no", data)
        self.assertEqual(data["shop_name"], "متجر الأمان")

    def test_worker_cv_download_requires_access_and_rate_limits(self):
        from django.core.files.uploadedfile import SimpleUploadedFile

        wp = WorkerProfile.objects.create(
            user=self.worker,
            worker_type=WorkerProfile.WorkerType.PROFESSIONAL,
            cv_file=SimpleUploadedFile("cv.pdf", b"%PDF-1.4 test", content_type="application/pdf"),
        )
        # صاحب محل غير مشترك وغير موثق يُمنع (403)
        self.client.force_login(self.shop_user)
        resp = self.client.get(reverse("accounts:worker_cv_download", args=[self.worker.pk]))
        self.assertEqual(resp.status_code, 403)

        # تجاوز حد المعدل (20 في الساعة) يرجع 429
        cache.set(f"cv_dl_rate:{self.shop_user.pk}", 20, timeout=3600)
        resp_rate = self.client.get(reverse("accounts:worker_cv_download", args=[self.worker.pk]))
        self.assertEqual(resp_rate.status_code, 429)
        wp.cv_file.delete(save=False)

    def test_sms_lockout_is_24h_and_tracks_session_without_ip_lock(self):
        from unittest.mock import MagicMock
        from .services.sms_gateway import get_phone_lockout_status, record_failed_attempt, reset_phone_lockout

        mock_cursor = MagicMock()
        # محاكاة المستوى 2 (10 محاولات) وبلوغ المحاولة 15
        mock_cursor.fetchone.return_value = (4, 2, False)
        mock_cm = MagicMock()
        mock_cm.__enter__.return_value = mock_cursor
        mock_cm.__exit__.return_value = False

        with patch("accounts.services.sms_gateway.connection.cursor", return_value=mock_cm):
            res = record_failed_attempt("770999888", client_ip="10.0.0.1", session_key="sess-1")
            self.assertTrue(res["is_locked"])
            self.assertFalse(res["is_permanent"])
            self.assertEqual(res["tier"], 3)
            self.assertEqual(res["remaining_seconds"], 86400)

        # تتبع الجلسة فقط: 5 محاولات خاطئة تقفل الجلسة مؤقتاً، لكن مستخدماً آخر على نفس الـ IP لا يُقفل
        for _ in range(5):
            sess_res = record_failed_attempt("", client_ip="10.0.0.2", session_key="sess-2")
        self.assertTrue(sess_res["is_locked"])
        self.assertFalse(sess_res["is_permanent"])
        status = get_phone_lockout_status("", client_ip="10.0.0.2", session_key="sess-2")
        self.assertTrue(status["is_locked"])
        other_session_same_ip = get_phone_lockout_status("", client_ip="10.0.0.2", session_key="sess-other")
        self.assertFalse(other_session_same_ip["is_locked"])
        reset_phone_lockout("", client_ip="10.0.0.2", session_key="sess-2")
        status_after = get_phone_lockout_status("", client_ip="10.0.0.2", session_key="sess-2")
        self.assertFalse(status_after["is_locked"])

    def test_worker_api_returns_locked_serializer_when_blocked_by_verification(self):
        wp = WorkerProfile.objects.create(
            user=self.worker,
            worker_type=WorkerProfile.WorkerType.PROFESSIONAL,
        )
        User.objects.filter(pk=self.shop_user.pk).update(
            profile_completed=True,
            verification_status=User.VerificationStatus.PENDING,
        )
        self.shop_user.refresh_from_db()
        self.client.force_login(self.shop_user)
        resp = self.client.get(f"/accounts/api/workers/{wp.pk}/")
        self.assertEqual(resp.status_code, 200)
        data = resp.json()
        self.assertTrue(data.get("is_locked"))
        self.assertNotIn("national_id", data)
        self.assertNotIn("cv_file", data)

    def test_daily_otp_counter_persisted_in_database(self):
        from .models import DailyOtpCounter
        from .views.views_auth import _get_daily_otp_count, _increment_daily_otp_count

        phone = "770888999"
        self.assertEqual(_get_daily_otp_count(phone), 0)
        self.assertEqual(_increment_daily_otp_count(phone), 1)
        self.assertEqual(_increment_daily_otp_count(phone), 2)
        cache.clear()
        self.assertEqual(_get_daily_otp_count(phone), 2)
        self.assertEqual(DailyOtpCounter.objects.filter(phone=phone).first().count, 2)

    def test_login_ignores_unsafe_next_redirect(self):
        resp = self.client.post(
            reverse("accounts:login") + "?next=https://evil.example/phish",
            {"phone": self.worker.phone, "password": "pass123456"},
        )
        self.assertEqual(resp.status_code, 302)
        self.assertNotIn("evil.example", resp.url)

    def test_push_subscribe_cannot_steal_other_users_endpoint(self):
        import json
        from .models import WebPushDevice

        WebPushDevice.objects.create(
            user=self.worker,
            endpoint="https://push.example/sub-123",
            p256dh="k1",
            auth="a1",
        )
        self.client.force_login(self.shop_user)
        resp = self.client.post(
            reverse("accounts:api_push_subscribe"),
            data=json.dumps({"endpoint": "https://push.example/sub-123", "keys": {"p256dh": "k2", "auth": "a2"}}),
            content_type="application/json",
        )
        self.assertEqual(resp.status_code, 200)
        device = WebPushDevice.objects.get(endpoint="https://push.example/sub-123")
        self.assertEqual(device.user_id, self.shop_user.pk)

    def test_worker_list_prefetches_skills_and_roles(self):
        from django.db import connection
        from django.test.utils import CaptureQueriesContext

        admin = User.objects.create_superuser(
            username="770000999",
            phone="770000999",
            password="adminPass123",
            full_name="مدير الاختبار",
        )
        self.client.force_login(admin)
        with CaptureQueriesContext(connection) as ctx:
            resp = self.client.get(reverse("accounts:worker_list"))
        self.assertEqual(resp.status_code, 200)
        self.assertLess(len(ctx), 40)

    def test_referral_ignores_unknown_phone_and_links_existing_user_id(self):
        from .models import ReferralRecord
        from .views.views_auth import _process_referral_and_discovery

        _process_referral_and_discovery(self.worker, {"referrer_phone": "779999999", "referrer_name": "وهمي"})
        self.assertFalse(ReferralRecord.objects.filter(referred_user=self.worker).exists())

        _process_referral_and_discovery(self.worker, {"referrer_phone": self.shop_user.phone, "referrer_name": "ناشر"})
        rec = ReferralRecord.objects.get(referred_user=self.worker)
        self.assertEqual(rec.referrer_id, self.shop_user.pk)
        self.assertEqual(rec.referrer_phone, self.shop_user.phone)

    def test_rate_without_relationship_rejected(self):
        from trust.models import Review

        User.objects.filter(pk=self.shop_user.pk).update(verification_status=User.VerificationStatus.VERIFIED)
        self.client.force_login(self.shop_user)
        url = reverse("rate_user", args=[self.worker.username])
        r = self.client.post(url, {"rating": 5, "comment": "ممتاز"})
        self.assertEqual(r.status_code, 302)
        self.assertFalse(Review.objects.filter(from_user=self.shop_user, to_user=self.worker).exists())

    def test_rate_after_accepted_application_succeeds(self):
        from jobs.models import Application, Job
        from trust.models import Review

        User.objects.filter(pk=self.shop_user.pk).update(verification_status=User.VerificationStatus.VERIFIED)
        job = Job.objects.create(shop_owner=self.shop_user, title="وظيفة اختبار", description="وصف")
        Application.objects.create(job=job, worker=self.worker, status=Application.Status.ACCEPTED)
        self.client.force_login(self.shop_user)
        url = reverse("rate_user", args=[self.worker.username])
        r = self.client.post(url, {"rating": 5, "comment": "ممتاز"})
        self.assertEqual(r.status_code, 302)
        rev = Review.objects.get(from_user=self.shop_user, to_user=self.worker)
        self.assertEqual(rev.rating, 5)
        self.assertEqual(rev.job, job)

    def test_duplicate_rating_updates_without_500(self):
        from jobs.models import Application, Job
        from trust.models import Review

        User.objects.filter(pk=self.shop_user.pk).update(verification_status=User.VerificationStatus.VERIFIED)
        job = Job.objects.create(shop_owner=self.shop_user, title="وظيفة اختبار", description="وصف")
        Application.objects.create(job=job, worker=self.worker, status=Application.Status.ACCEPTED)
        self.client.force_login(self.shop_user)
        url = reverse("rate_user", args=[self.worker.username])
        r1 = self.client.post(url, {"rating": 5, "comment": "ممتاز"})
        self.assertEqual(r1.status_code, 302)
        r2 = self.client.post(url, {"rating": 4, "comment": "تحديث"})
        self.assertEqual(r2.status_code, 302)
        self.assertEqual(Review.objects.filter(from_user=self.shop_user, to_user=self.worker).count(), 1)
        self.assertEqual(Review.objects.get(from_user=self.shop_user, to_user=self.worker).rating, 4)

    def test_dead_image_fields_removed_from_forms_and_clear_verification_keeps_them(self):
        from .forms import InstitutionCompleteProfileForm, ShopCompleteProfileForm, WorkerCorrectionForm
        from .models import ShopProfile

        self.assertNotIn("shop_image", ShopCompleteProfileForm().fields)
        self.assertIn("id_image", ShopCompleteProfileForm().fields)
        self.assertNotIn("institution_image", InstitutionCompleteProfileForm().fields)
        self.assertIn("id_image", InstitutionCompleteProfileForm().fields)
        self.assertNotIn("profile_picture", WorkerCorrectionForm().fields)
        self.assertIn("id_image", WorkerCorrectionForm().fields)

        sp = ShopProfile.objects.create(
            user=self.shop_user,
            shop_name="محل",
            id_image="shop_ids/id.webp",
            shop_image="shop_photos/shop.webp",
        )
        self.shop_user.clear_verification_images()
        sp.refresh_from_db()
        self.assertFalse(bool(sp.id_image))
        self.assertEqual(sp.shop_image.name, "shop_photos/shop.webp")


class LegacyCityCorrectionFormTests(TestCase):
    def setUp(self):
        self.user = User.objects.create_user(
            username="legacy_city_user",
            phone="770009991",
            password="test-pass-123",
            full_name="مستخدم قديم",
            role=User.Roles.WORKER,
            city="جبلة",
            verification_status=User.VerificationStatus.REJECTED,
        )
        self.client = Client()
        self.client.force_login(self.user)

    def test_legacy_city_maps_to_governorate_and_saves(self):
        url = reverse("accounts:fix_verification")
        response = self.client.get(url)
        self.assertEqual(response.status_code, 200)
        self.assertEqual(response.context["form"].initial["city"], "إب")
        self.assertContains(response, 'value="إب" selected')

        save_response = self.client.post(
            url,
            {
                "full_name": "مستخدم قديم",
                "city": "إب",
                "district": "جبلة",
                "bio": "نبذة",
                "notes": "",
            },
        )
        self.assertEqual(save_response.status_code, 302)
        self.user.refresh_from_db()
        self.assertEqual(self.user.city, "إب")
        self.assertEqual(self.user.verification_status, User.VerificationStatus.PENDING)
