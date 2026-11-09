from datetime import timedelta
from django.conf import settings
from django.contrib.auth import get_user_model
from django.test import TestCase, Client
from django.urls import reverse
from django.utils import timezone

from accounts.views import _make_otp_code, _issue_otp

User = get_user_model()


class OTPVerificationTests(TestCase):
    def setUp(self):
        self.client = Client()
        self.user = User.objects.create_user(
            username="771234567",
            phone="771234567",
            full_name="مستخدم تجريبي",
            is_active=False,
        )

    def test_default_dev_otp_code_is_1234(self):
        """التحقق من أن الرمز الافتراضي في مرحلة التطوير هو 1234"""
        code = _make_otp_code()
        self.assertEqual(code, "1234")
        self.assertEqual(getattr(settings, "OTP_DEV_CODE", None), "1234")
        self.assertTrue(getattr(settings, "OTP_DEV_MODE", False))

    def test_verify_otp_with_wrong_code_shows_error_message_and_field_error(self):
        """عند إدخال رمز خاطئ، تظهر الرسالة في التنبيهات وتحت حقل الإدخال أيضاً"""
        session = self.client.session
        session["otp_user_id"] = self.user.pk
        session["otp_phone"] = self.user.phone
        session["otp_code"] = "1234"
        session["otp_purpose"] = "register"
        session["otp_expires_at"] = (timezone.now() + timedelta(minutes=3)).isoformat()
        session.save()

        response = self.client.post(reverse("accounts:verify_otp"), {"code": "9999"})
        self.assertEqual(response.status_code, 200)

        # رسالة الخطأ موجودة في context
        self.assertIn("error", response.context)
        self.assertIn("رمز التحقق المدخل غير صحيح", response.context["error"])

        # محتوى الصفحة يحتوي على حقل الخطأ والتوضيح تحت الحقل
        content = response.content.decode("utf-8")
        self.assertIn("is-invalid", content)
        self.assertIn("otp-field-error", content)
        self.assertIn("رمز التحقق المدخل غير صحيح", content)

        # المستخدم لم يُفعّل بعد
        self.user.refresh_from_db()
        self.assertFalse(self.user.is_active)

    def test_verify_otp_with_default_code_succeeds(self):
        """عند إدخال الرمز الافتراضي 1234 يتم التحقق بنجاح وتفعيل الحساب"""
        session = self.client.session
        session["otp_user_id"] = self.user.pk
        session["otp_phone"] = self.user.phone
        session["otp_code"] = "1234"
        session["otp_purpose"] = "register"
        session["otp_expires_at"] = (timezone.now() + timedelta(minutes=3)).isoformat()
        session.save()

        response = self.client.post(reverse("accounts:verify_otp"), {"code": "1234"})
        self.assertEqual(response.status_code, 302)
        self.assertEqual(response.url, reverse("accounts:set_password"))

        self.user.refresh_from_db()
        self.assertTrue(self.user.is_active)
