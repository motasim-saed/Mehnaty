from unittest.mock import patch

from django.contrib.auth import get_user_model
from django.test import Client, TestCase
from django.urls import reverse

from accounts.models import ActivityRole, PlatformSettings, ShopActivityCategory, ShopProfile, WorkerProfile

User = get_user_model()


class SecurityFixesAndAuthFlowsTests(TestCase):
    @patch("accounts.views.views_auth.send_sms_otp", return_value=(True, "ok", None))
    def test_set_password_takeover_blocked_without_otp_verified_for(self, _mock_sms):
        victim = User.objects.create_user(
            username="770001111",
            phone="770001111",
            password="StrongPassword123",
            role=User.Roles.WORKER,
            is_active=True,
        )
        WorkerProfile.objects.create(user=victim, worker_type=WorkerProfile.WorkerType.PROFESSIONAL)

        attacker_client = Client()
        # 1) verify_otp must ignore phone in GET/POST
        resp_get = attacker_client.get(reverse("accounts:verify_otp"), {"phone": "770001111"})
        self.assertRedirects(resp_get, reverse("accounts:login"), fetch_redirect_response=False)

        resp_post = attacker_client.post(reverse("accounts:verify_otp"), {"phone": "770001111", "code": "1234"})
        self.assertRedirects(resp_post, reverse("accounts:login"), fetch_redirect_response=False)

        # 2) set_password_view must reject when otp_verified_for != user.pk
        session = attacker_client.session
        session["set_password_user_id"] = victim.pk
        session.save()
        resp_set = attacker_client.post(
            reverse("accounts:set_password"),
            {"password1": "Hacked12345", "password2": "Hacked12345"},
        )
        self.assertRedirects(resp_set, reverse("accounts:login"), fetch_redirect_response=False)
        victim.refresh_from_db()
        self.assertTrue(victim.check_password("StrongPassword123"))

        # 3) Even if otp_verified_for matches, reject if user has usable password and password_reset_pending=False
        session = attacker_client.session
        session["set_password_user_id"] = victim.pk
        session["otp_verified_for"] = victim.pk
        session.save()
        resp_set2 = attacker_client.post(
            reverse("accounts:set_password"),
            {"password1": "Hacked12345", "password2": "Hacked12345"},
        )
        self.assertRedirects(resp_set2, reverse("accounts:login"), fetch_redirect_response=False)
        victim.refresh_from_db()
        self.assertTrue(victim.check_password("StrongPassword123"))

    @patch("accounts.views.views_auth.send_sms_otp", return_value=(True, "ok", None))
    def test_is_blocked_prevents_otp_and_login_without_touching_is_active(self, _mock_sms):
        from django.test import RequestFactory
        from accounts.views.views_auth import _complete_otp_verification, _issue_email_otp, _issue_otp

        blocked = User.objects.create_user(
            username="770002222",
            phone="770002222",
            email="blocked@example.com",
            password="UserPass123",
            role=User.Roles.WORKER,
            is_active=True,
            is_blocked=True,
        )
        WorkerProfile.objects.create(user=blocked, worker_type=WorkerProfile.WorkerType.PROFESSIONAL)

        req = RequestFactory().get("/")
        req.session = self.client.session

        self.assertIsNone(_issue_otp(req, blocked, purpose="login"))
        self.assertIsNone(_issue_email_otp(req, blocked, purpose="reset_password"))

        # login_view rejects blocked user
        login_resp = self.client.post(
            reverse("accounts:login"),
            {"phone": "770002222", "password": "UserPass123"},
        )
        self.assertEqual(login_resp.status_code, 200)
        self.assertFalse(login_resp.wsgi_request.user.is_authenticated)

        # set_password_view rejects blocked user
        session = self.client.session
        session["set_password_user_id"] = blocked.pk
        session["otp_verified_for"] = blocked.pk
        session.save()
        blocked.password_reset_pending = True
        blocked.save(update_fields=["password_reset_pending"])
        set_pw_resp = self.client.post(
            reverse("accounts:set_password"),
            {"password1": "NewPass1234", "password2": "NewPass1234"},
        )
        self.assertRedirects(set_pw_resp, reverse("accounts:login"), fetch_redirect_response=False)

        # _complete_otp_verification rejects blocked user
        c_req = RequestFactory().post("/")
        c_req.session = self.client.session
        from django.contrib.messages.storage.fallback import FallbackStorage
        c_req._messages = FallbackStorage(c_req)
        comp_resp = _complete_otp_verification(c_req, blocked, "770002222", "1234")
        self.assertEqual(comp_resp.status_code, 302)
        self.assertEqual(comp_resp.url, reverse("accounts:login"))

        blocked.refresh_from_db()
        self.assertTrue(blocked.is_active)

    @patch("accounts.views.views_auth.send_sms_otp", return_value=(True, "ok", None))
    def test_manual_auth_flows_register_reset_and_login(self, _mock_sms):
        # Flow 1: New registration -> OTP -> Set password -> Dashboard
        reg_user = User.objects.create_user(
            username="770003333",
            phone="770003333",
            role=User.Roles.WORKER,
            is_active=False,
        )
        reg_user.set_unusable_password()
        reg_user.save()
        WorkerProfile.objects.create(user=reg_user, worker_type=WorkerProfile.WorkerType.PROFESSIONAL)

        from django.test import RequestFactory
        from accounts.views.views_auth import _issue_otp

        c1 = Client()
        req = RequestFactory().get("/")
        req.session = c1.session
        code = _issue_otp(req, reg_user, purpose="register")
        req.session.save()
        self.assertTrue(code)

        v_resp = c1.post(reverse("accounts:verify_otp"), {"code": code})
        self.assertRedirects(v_resp, reverse("accounts:set_password"), fetch_redirect_response=False)
        self.assertEqual(c1.session.get("otp_verified_for"), reg_user.pk)

        p_resp = c1.post(reverse("accounts:set_password"), {"password1": "NewSecret123", "password2": "NewSecret123"})
        self.assertRedirects(p_resp, reverse("accounts:dashboard"), fetch_redirect_response=False)
        self.assertIsNone(c1.session.get("otp_verified_for"))
        reg_user.refresh_from_db()
        self.assertTrue(reg_user.is_active)
        self.assertTrue(reg_user.check_password("NewSecret123"))

        # Flow 2: Forgot password -> OTP -> New password -> Dashboard
        c2 = Client()
        f_resp = c2.post(reverse("accounts:forgot_password"), {"phone": "770003333"})
        self.assertRedirects(f_resp, reverse("accounts:verify_otp"), fetch_redirect_response=False)
        reg_user.refresh_from_db()
        self.assertTrue(reg_user.password_reset_pending)

        v2_resp = c2.post(reverse("accounts:verify_otp"), {"code": reg_user.pending_otp_code})
        self.assertRedirects(v2_resp, reverse("accounts:set_password"), fetch_redirect_response=False)
        self.assertEqual(c2.session.get("otp_verified_for"), reg_user.pk)

        p2_resp = c2.post(reverse("accounts:set_password"), {"password1": "ResetSecret123", "password2": "ResetSecret123"})
        self.assertRedirects(p2_resp, reverse("accounts:dashboard"), fetch_redirect_response=False)
        self.assertIsNone(c2.session.get("otp_verified_for"))
        reg_user.refresh_from_db()
        self.assertFalse(reg_user.password_reset_pending)
        self.assertTrue(reg_user.check_password("ResetSecret123"))

        # Flow 3: Normal login with existing account
        c3 = Client()
        l_resp = c3.post(reverse("accounts:login"), {"phone": "770003333", "password": "ResetSecret123"})
        self.assertRedirects(l_resp, reverse("accounts:dashboard"), fetch_redirect_response=False)

    @patch("accounts.views.views_auth.send_sms_otp", return_value=(True, "ok", None))
    def test_otp_verified_at_expiry_and_forgot_password_lockout_isolation(self, _mock_sms):
        from datetime import timedelta
        from django.utils import timezone
        from accounts.auth_flow import PENDING_FLOW_COOKIE

        user = User.objects.create_user(
            username="770004444",
            phone="770004444",
            password="OldPassword123",
            role=User.Roles.WORKER,
            is_active=True,
        )
        WorkerProfile.objects.create(user=user, worker_type=WorkerProfile.WorkerType.PROFESSIONAL)

        # 1) Expired otp_verified_at (> 10 minutes) must be rejected in set_password_view
        user.password_reset_pending = True
        user.save(update_fields=["password_reset_pending"])

        c = Client()
        session = c.session
        session["set_password_user_id"] = user.pk
        session["otp_verified_for"] = user.pk
        session["otp_verified_at"] = (timezone.now() - timedelta(minutes=11)).timestamp()
        session.save()

        resp = c.post(
            reverse("accounts:set_password"),
            {"password1": "NewPass1234", "password2": "NewPass1234"},
        )
        self.assertRedirects(resp, reverse("accounts:login"), fetch_redirect_response=False)
        self.assertIsNone(c.session.get("otp_verified_for"))
        self.assertIsNone(c.session.get("otp_verified_at"))

        # 2) forgot_password_view lockout must NOT bind session or cookie to user
        c_lock = Client()
        with patch(
            "accounts.views.views_auth.get_phone_lockout_status",
            return_value={"is_locked": True, "remaining_seconds": 300},
        ):
            lock_resp = c_lock.post(reverse("accounts:forgot_password"), {"phone": "770004444"})
        self.assertRedirects(lock_resp, reverse("accounts:verify_otp"), fetch_redirect_response=False)
        self.assertIsNone(c_lock.session.get("otp_user_id"))
        self.assertIsNone(c_lock.session.get("otp_verified_for"))
        self.assertNotIn(PENDING_FLOW_COOKIE, lock_resp.cookies)

    def test_middleware_logs_out_blocked_user_and_cv_post_from_review(self):
        from django.core.files.uploadedfile import SimpleUploadedFile

        # 1) Middleware forces logout for blocked authenticated user
        blocked = User.objects.create_user(
            username="770005555",
            phone="770005555",
            password="UserPass123",
            role=User.Roles.WORKER,
            is_active=True,
            is_blocked=False,
        )
        WorkerProfile.objects.create(
            user=blocked,
            worker_type=WorkerProfile.WorkerType.PROFESSIONAL,
            cv_file=SimpleUploadedFile("cv.pdf", b"%PDF-1.4 test", content_type="application/pdf"),
        )
        c = Client()
        self.assertTrue(c.login(username="770005555", password="UserPass123"))
        blocked.is_blocked = True
        blocked.save(update_fields=["is_blocked"])

        resp = c.get(reverse("accounts:dashboard"))
        self.assertRedirects(resp, reverse("accounts:login"), fetch_redirect_response=False)
        self.assertNotIn("_auth_user_id", c.session)

        # 2) Admin/staff can open applicant CV via POST (pending_applicants flow)
        staff = User.objects.create_user(
            username="770006666",
            phone="770006666",
            password="StaffPass123",
            role=User.Roles.WORKER,
            is_active=True,
            is_staff=True,
        )
        c_staff = Client()
        self.assertTrue(c_staff.login(username="770006666", password="StaffPass123"))
        cv_resp = c_staff.post(reverse("accounts:worker_cv_download", args=[blocked.pk]))
        self.assertIn(cv_resp.status_code, (200, 302))
        if cv_resp.status_code == 302:
            self.assertNotIn("/accounts/login", cv_resp.url)

    def test_purge_expired_jobs_excludes_done_in_progress_and_closed(self):
        from datetime import timedelta
        from django.utils import timezone
        from jobs.models import Job
        from jobs.services import purge_expired_jobs

        employer = User.objects.create_user(
            username="770007777",
            phone="770007777",
            password="EmpPass123",
            role=User.Roles.SHOP_OWNER,
            is_active=True,
        )
        past = timezone.now() - timedelta(days=2)
        j_open = Job.objects.create(shop_owner=employer, title="Open", status=Job.Status.OPEN, expires_at=past)
        j_done = Job.objects.create(shop_owner=employer, title="Done", status=Job.Status.DONE, expires_at=past)
        j_prog = Job.objects.create(shop_owner=employer, title="InProg", status=Job.Status.IN_PROGRESS, expires_at=past)
        j_closed = Job.objects.create(shop_owner=employer, title="Closed", status=Job.Status.CLOSED, expires_at=past)

        archived = purge_expired_jobs()
        self.assertEqual(archived, 1)
        j_open.refresh_from_db()
        j_done.refresh_from_db()
        j_prog.refresh_from_db()
        j_closed.refresh_from_db()
        self.assertEqual(j_open.status, Job.Status.EXPIRED)
        self.assertEqual(j_done.status, Job.Status.DONE)
        self.assertEqual(j_prog.status, Job.Status.IN_PROGRESS)
        self.assertEqual(j_closed.status, Job.Status.CLOSED)

    def test_gateway_api_requires_valid_secret_token(self):
        from django.test import override_settings

        with override_settings(GATEWAY_SECRET_TOKEN="test-gw-secret-123"):
            with patch("accounts.views.views_gateway.fetch_gateway_requests", return_value={"pending": [], "recent": []}):
                unauth_resp = self.client.get(reverse("accounts:api_gateway_pending"))
                self.assertEqual(unauth_resp.status_code, 403)

                bad_resp = self.client.get(
                    reverse("accounts:api_gateway_pending"),
                    HTTP_X_GATEWAY_TOKEN="wrong-token",
                )
                self.assertEqual(bad_resp.status_code, 403)

                ok_resp = self.client.get(
                    reverse("accounts:api_gateway_pending"),
                    HTTP_X_GATEWAY_TOKEN="test-gw-secret-123",
                )
                self.assertEqual(ok_resp.status_code, 200)
                self.assertEqual(ok_resp.json(), {"pending": [], "recent": []})

            with patch("accounts.views.views_gateway.update_sms_request_status", return_value=True):
                st_unauth = self.client.post(
                    reverse("accounts:api_gateway_update_status"),
                    data='{"id":"1","status":"sent"}',
                    content_type="application/json",
                )
                self.assertEqual(st_unauth.status_code, 403)

                st_ok = self.client.post(
                    reverse("accounts:api_gateway_update_status"),
                    data='{"id":"1","status":"sent"}',
                    content_type="application/json",
                    HTTP_X_GATEWAY_TOKEN="test-gw-secret-123",
                )
                self.assertEqual(st_ok.status_code, 200)

            with patch("accounts.views.views_gateway.update_gateway_heartbeat", return_value=True):
                hb_ok = self.client.post(
                    reverse("accounts:api_gateway_heartbeat"),
                    data='{"online":true,"sim_number":"770000000"}',
                    content_type="application/json",
                    HTTP_X_GATEWAY_TOKEN="test-gw-secret-123",
                )
                self.assertEqual(hb_ok.status_code, 200)

