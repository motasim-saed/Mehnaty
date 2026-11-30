import json

from django.test import TestCase
from django.urls import reverse

from accounts.models import User, WebPushDevice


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
