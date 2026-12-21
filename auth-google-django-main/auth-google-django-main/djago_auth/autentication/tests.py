import os
from unittest.mock import patch

from django.contrib.auth import get_user_model
from django.http import HttpResponseRedirect
from django.core.management import call_command
from django.core.management.base import CommandError
from django.test import TestCase, override_settings
from django.urls import reverse


User = get_user_model()


class AuthenticationViewTests(TestCase):
    def test_dashboard_redirects_anonymous_user_to_login(self):
        response = self.client.get(reverse("autentication:dashboard"))

        self.assertRedirects(
            response,
            f"{reverse('autentication:login')}?next={reverse('autentication:dashboard')}",
        )

    def test_authenticated_user_can_see_dashboard(self):
        user = User.objects.create_user(username="student", password="safe-password")
        self.client.force_login(user)

        response = self.client.get(reverse("autentication:dashboard"))

        self.assertEqual(response.status_code, 200)
        self.assertContains(response, "student")

    def test_authenticated_user_is_redirected_away_from_login(self):
        user = User.objects.create_user(username="student", password="safe-password")
        self.client.force_login(user)

        response = self.client.get(reverse("autentication:login"))

        self.assertRedirects(response, reverse("autentication:dashboard"))

    def test_logout_only_accepts_post(self):
        response = self.client.get(reverse("autentication:logout"))

        self.assertEqual(response.status_code, 405)

    @override_settings(
        AUTHLIB_OAUTH_CLIENTS={"google": {"client_id": "", "client_secret": ""}}
    )
    def test_google_login_explains_missing_configuration(self):
        response = self.client.get(reverse("autentication:login_with_google"), follow=True)

        self.assertContains(response, "Google OAuth no está configurado")

    @override_settings(
        AUTHLIB_OAUTH_CLIENTS={
            "google": {"client_id": "client-id", "client_secret": "client-secret"}
        }
    )
    @patch("autentication.views.oauth.google.authorize_redirect")
    def test_google_login_builds_callback_url(self, authorize_redirect):
        authorize_redirect.return_value = HttpResponseRedirect("https://accounts.google.com/")

        self.client.get(reverse("autentication:login_with_google"))

        callback_url = authorize_redirect.call_args.args[1]
        self.assertEqual(
            callback_url,
            f"http://testserver{reverse('autentication:google_auth_callback')}",
        )

    @patch("autentication.views.oauth.google.authorize_access_token")
    def test_callback_creates_and_authenticates_user(self, authorize_access_token):
        authorize_access_token.return_value = {
            "userinfo": {
                "email": "student@example.com",
                "email_verified": True,
                "given_name": "Ada",
                "family_name": "Lovelace",
            }
        }

        response = self.client.get(reverse("autentication:google_auth_callback"))

        user = User.objects.get(username="student@example.com")
        self.assertEqual(user.first_name, "Ada")
        self.assertEqual(int(self.client.session["_auth_user_id"]), user.pk)
        self.assertRedirects(response, reverse("autentication:dashboard"))

    @patch("autentication.views.oauth.google.authorize_access_token")
    def test_callback_rejects_userinfo_without_email(self, authorize_access_token):
        authorize_access_token.return_value = {"userinfo": {"given_name": "Sin correo"}}

        response = self.client.get(
            reverse("autentication:google_auth_callback"), follow=True
        )

        self.assertContains(response, "Google no devolvió un correo verificado")
        self.assertEqual(User.objects.count(), 0)

    @patch("autentication.views.oauth.google.authorize_access_token")
    def test_callback_rejects_unverified_email(self, authorize_access_token):
        authorize_access_token.return_value = {
            "userinfo": {
                "email": "unverified@example.com",
                "email_verified": False,
            }
        }

        response = self.client.get(
            reverse("autentication:google_auth_callback"), follow=True
        )

        self.assertContains(response, "Google no devolvió un correo verificado")
        self.assertEqual(User.objects.count(), 0)

    @patch("autentication.views.oauth.google.authorize_access_token")
    def test_callback_handles_provider_errors(self, authorize_access_token):
        authorize_access_token.side_effect = RuntimeError("provider unavailable")

        response = self.client.get(
            reverse("autentication:google_auth_callback"), follow=True
        )

        self.assertContains(response, "No fue posible iniciar sesión con Google")
        self.assertEqual(User.objects.count(), 0)


class CreateEducationalSuperuserTests(TestCase):
    credentials = {
        "DJANGO_SUPERUSER_USERNAME": "admin",
        "DJANGO_SUPERUSER_EMAIL": "admin@example.com",
        "DJANGO_SUPERUSER_PASSWORD": "educational-password",
    }

    def test_command_creates_superuser(self):
        with patch.dict(os.environ, self.credentials, clear=False):
            call_command("create_educational_superuser")

        user = User.objects.get(username="admin")
        self.assertTrue(user.is_superuser)
        self.assertTrue(user.check_password("educational-password"))

    def test_command_is_idempotent(self):
        User.objects.create_superuser("admin", "old@example.com", "original-password")

        with patch.dict(os.environ, self.credentials, clear=False):
            call_command("create_educational_superuser")

        user = User.objects.get(username="admin")
        self.assertTrue(user.check_password("original-password"))

    def test_command_requires_username_and_password(self):
        with patch.dict(os.environ, {}, clear=True):
            with self.assertRaises(CommandError):
                call_command("create_educational_superuser")
