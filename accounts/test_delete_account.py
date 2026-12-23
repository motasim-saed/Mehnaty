import hashlib
import shutil
import tempfile
from unittest.mock import patch

from django.conf import settings
from django.core.cache import cache
from django.core.files.uploadedfile import SimpleUploadedFile
from django.test import TestCase, override_settings
from django.urls import reverse

from accounts.auth_flow import PENDING_FLOW_COOKIE
from accounts.models import (
    AccountDeletionAudit,
    DailyOtpCounter,
    Notification,
    NotificationRecipient,
    User,
    WebPushDevice,
    WorkerProfile,
)
from jobs.models import Application, Job


class SelfDeleteAccountTests(TestCase):
    def setUp(self):
        cache.clear()
        self.temp_media = tempfile.mkdtemp()
        self.addCleanup(lambda: shutil.rmtree(self.temp_media, ignore_errors=True))

    def _create_worker(self, phone="771234567", email=""):
        user = User.objects.create_user(
            username=phone,
            phone=phone,
            email=email,
            password="StrongPassword123",
            role=User.Roles.WORKER,
            first_name="عامل اختبار",
            is_active=True,
        )
        return user

    @patch("accounts.views.views_auth.send_sms_otp", return_value=True)
    @patch("accounts.views.views_auth.reset_phone_lockout", return_value=None)
    @patch("accounts.views.views_auth.mark_sms_verified", return_value=None)
    @patch("accounts.views.views_auth.get_phone_lockout_status", return_value={"is_locked": False})
    @patch("accounts.views.views_delete_account.get_phone_lockout_status", return_value={"is_locked": False})
    def test_delete_account_via_sms_and_cleanup_files_rows_and_re_register(
        self, _lock1, _lock2, _mark, _reset, _sms
    ):
        with override_settings(MEDIA_ROOT=self.temp_media):
            user = self._create_worker(phone="771234567", email="")
            profile = WorkerProfile.objects.create(
                user=user,
                worker_type=WorkerProfile.WorkerType.PROFESSIONAL,
                id_image=SimpleUploadedFile("id.png", b"fake-image-bytes", content_type="image/png"),
                cv_file=SimpleUploadedFile("cv.pdf", b"%PDF-1.4 fake cv", content_type="application/pdf"),
            )
            id_image_name = profile.id_image.name
            cv_file_name = profile.cv_file.name
            storage = profile.id_image.storage
            self.assertTrue(storage.exists(id_image_name))
            self.assertTrue(storage.exists(cv_file_name))

            WebPushDevice.objects.create(
                user=user,
                endpoint="https://example.com/push/delete-test",
                p256dh="p256dh-key",
                auth="auth-key",
            )
            employer = self._create_worker(phone="779999999", email="")
            employer.role = User.Roles.SHOP_OWNER
            employer.save(update_fields=["role"])
            job = Job.objects.create(shop_owner=employer, title="وظيفة اختبار", description="وصف")
            Application.objects.create(job=job, worker=user)
            notif = Notification.objects.create(title="تنبيه", message="رسالة")
            NotificationRecipient.objects.create(notification=notif, user=user)

            self.client.force_login(user)

            # لا يظهر خيار البريد عندما لا يملك المستخدم بريداً
            resp_get = self.client.get(reverse("accounts:delete_account_request"))
            self.assertEqual(resp_get.status_code, 200)
            self.assertNotContains(resp_get, 'value="email"')

            # طلب رمز التحقق عبر SMS
            resp_post = self.client.post(
                reverse("accounts:delete_account_request"),
                {"delivery_method": "phone", "reason": "لم أعد بحاجة للحساب"},
            )
            self.assertRedirects(resp_post, reverse("accounts:verify_otp"), fetch_redirect_response=False)
            self.assertEqual(resp_post.cookies[PENDING_FLOW_COOKIE].value, "")

            user.refresh_from_db()
            self.assertEqual(user.pending_otp_purpose, User.OtpPurpose.DELETE_ACCOUNT)
            self.assertEqual(user.auth_progress_step, "")
            self.assertNotEqual(user.last_visited_url, reverse("accounts:verify_otp"))
            otp_code = user.pending_otp_code
            self.assertTrue(otp_code)

            # تأكيد الرمز في verify_otp
            resp_verify = self.client.post(reverse("accounts:verify_otp"), {"code": otp_code})
            self.assertRedirects(resp_verify, reverse("accounts:delete_account_confirm"), fetch_redirect_response=False)
            self.assertEqual(self.client.session.get("delete_account_verified"), user.pk)

            # تنفيذ الحذف النهائي
            user_pk = user.pk
            resp_exec = self.client.post(reverse("accounts:delete_account_execute"))
            self.assertRedirects(resp_exec, reverse("accounts:account_deleted"), fetch_redirect_response=False)

            # التحقق من حذف الملفات من التخزين
            self.assertFalse(storage.exists(id_image_name))
            self.assertFalse(storage.exists(cv_file_name))

            # التحقق من حذف كافة الصفوف المرتبطة
            self.assertFalse(User.objects.filter(pk=user_pk).exists())
            self.assertFalse(WorkerProfile.objects.filter(user_id=user_pk).exists())
            self.assertFalse(WebPushDevice.objects.filter(user_id=user_pk).exists())
            self.assertFalse(Application.objects.filter(worker_id=user_pk).exists())
            self.assertFalse(NotificationRecipient.objects.filter(user_id=user_pk).exists())
            self.assertEqual(DailyOtpCounter.objects.filter(phone="771234567").count(), 0)

            # التحقق من سجل التدقيق
            expected_hash = hashlib.sha256(
                f"{settings.SECRET_KEY}:{user_pk}".encode("utf-8")
            ).hexdigest()
            audit = AccountDeletionAudit.objects.get()
            self.assertEqual(audit.user_id_hash, expected_hash)
            self.assertEqual(audit.channel, "phone")
            self.assertEqual(audit.reason, "لم أعد بحاجة للحساب")

            # الرقم يقدر يسجل من جديد
            new_user = self._create_worker(phone="771234567", email="")
            self.assertTrue(User.objects.filter(pk=new_user.pk, phone="771234567").exists())

    @patch("django.core.mail.send_mail", return_value=1)
    @patch("accounts.views.views_auth.reset_phone_lockout", return_value=None)
    @patch("accounts.views.views_auth.mark_sms_verified", return_value=None)
    @patch("accounts.views.views_auth.get_phone_lockout_status", return_value={"is_locked": False})
    @patch("accounts.views.views_delete_account.get_phone_lockout_status", return_value={"is_locked": False})
    def test_delete_account_via_email(self, _lock1, _lock2, _mark, _reset, _send_mail):
        user = self._create_worker(phone="772223334", email="worker@example.com")
        self.client.force_login(user)

        resp_get = self.client.get(reverse("accounts:delete_account_request"))
        self.assertEqual(resp_get.status_code, 200)
        self.assertContains(resp_get, 'value="email"')

        resp_post = self.client.post(
            reverse("accounts:delete_account_request"),
            {"delivery_method": "email", "reason": "الخصوصية"},
        )
        self.assertRedirects(resp_post, reverse("accounts:verify_otp"), fetch_redirect_response=False)

        user.refresh_from_db()
        otp_code = user.pending_otp_code
        self.assertEqual(user.pending_otp_purpose, User.OtpPurpose.DELETE_ACCOUNT)

        resp_verify = self.client.post(reverse("accounts:verify_otp"), {"code": otp_code})
        self.assertRedirects(resp_verify, reverse("accounts:delete_account_confirm"), fetch_redirect_response=False)

        user_pk = user.pk
        resp_exec = self.client.post(reverse("accounts:delete_account_execute"))
        self.assertRedirects(resp_exec, reverse("accounts:account_deleted"), fetch_redirect_response=False)

        self.assertFalse(User.objects.filter(pk=user_pk).exists())
        audit = AccountDeletionAudit.objects.get()
        self.assertEqual(audit.channel, "email")
        self.assertEqual(audit.reason, "الخصوصية")

    def test_delete_execute_without_session_flag_redirects_to_request(self):
        user = self._create_worker(phone="773334445")
        self.client.force_login(user)

        resp_confirm = self.client.get(reverse("accounts:delete_account_confirm"))
        self.assertRedirects(resp_confirm, reverse("accounts:delete_account_request"), fetch_redirect_response=False)

        resp_exec = self.client.post(reverse("accounts:delete_account_execute"))
        self.assertRedirects(resp_exec, reverse("accounts:delete_account_request"), fetch_redirect_response=False)
        self.assertTrue(User.objects.filter(pk=user.pk).exists())

    def test_delete_execute_with_mismatched_session_user_redirects_to_request(self):
        user = self._create_worker(phone="774445556")
        other = self._create_worker(phone="775556667")
        self.client.force_login(user)

        session = self.client.session
        session["delete_account_verified"] = other.pk
        session.save()

        resp_exec = self.client.post(reverse("accounts:delete_account_execute"))
        self.assertRedirects(resp_exec, reverse("accounts:delete_account_request"), fetch_redirect_response=False)
        self.assertTrue(User.objects.filter(pk=user.pk).exists())

    def test_delete_execute_rejects_get_with_405(self):
        user = self._create_worker(phone="776667778")
        self.client.force_login(user)

        resp = self.client.get(reverse("accounts:delete_account_execute"))
        self.assertEqual(resp.status_code, 405)

    def test_settings_requires_login_and_renders_sections(self):
        resp_anon = self.client.get(reverse("accounts:settings"))
        self.assertEqual(resp_anon.status_code, 302)

        user = self._create_worker(phone="777888999")
        self.client.force_login(user)
        resp = self.client.get(reverse("accounts:settings"))
        self.assertEqual(resp.status_code, 200)
        self.assertContains(resp, "الحساب")
        self.assertContains(resp, "التطبيق")
        self.assertContains(resp, "الأمان")
        self.assertContains(resp, "البصمة")
        self.assertContains(resp, "قريباً")
        self.assertContains(resp, 'id="accountBottomSheet"')
        self.assertNotContains(resp, "data-pwa-install-quick")

