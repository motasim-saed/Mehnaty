import json
from datetime import timedelta
from unittest.mock import patch

from django.core.cache import cache
from django.test import Client, TestCase
from django.urls import reverse
from django.utils import timezone

from accounts.auth_flow import PENDING_FLOW_COOKIE
from accounts.models import User, WebPushDevice, WorkerProfile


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
        self.assertContains(response, "مشترك حالياً")
        self.assertContains(response, "إلغاء الاشتراك")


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

        # تعيين كلمة المرور والانتقال التلقائي لخطوة الإعداد الأولي
        pw_resp = fresh_client2.post(
            reverse("accounts:set_password"),
            {"password1": "secret123", "password2": "secret123"},
        )
        self.assertRedirects(pw_resp, reverse("accounts:academic_onboarding"), fetch_redirect_response=False)

        user.refresh_from_db()
        self.assertTrue(user.check_password("secret123"))
        self.assertEqual(user.auth_progress_step, User.AuthProgressStep.ACADEMIC_ONBOARDING)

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

    def test_forgot_password_deletes_old_password_and_allows_otp_on_login(self, *_):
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
        self.assertFalse(user.has_usable_password())
        self.assertTrue(user.password_reset_pending)
        self.assertTrue(user.pending_otp_code)
        otp_code = user.pending_otp_code

        # محاولة الدخول بكلمة المرور القديمة من متصفح آخر
        cache.clear()
        fresh_client = Client()
        old_pw_resp = fresh_client.post(
            reverse("accounts:login"),
            {"phone": "773333444", "password": "oldPassword99"},
        )
        self.assertEqual(old_pw_resp.status_code, 200)
        self.assertContains(old_pw_resp, "تم طلب كود تحقق")
        self.assertContains(old_pw_resp, reverse("accounts:verify_otp"))

        # إدخال رمز التحقق الصحيح في شاشة تسجيل الدخول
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
