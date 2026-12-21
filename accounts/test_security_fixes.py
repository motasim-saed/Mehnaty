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

