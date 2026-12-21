from io import StringIO
from unittest.mock import Mock, patch
from urllib.parse import parse_qs, urlparse

from django.contrib.auth import get_user_model
from django.core.management import call_command
from django.db import IntegrityError, transaction
from django.test import TestCase, override_settings
from django.urls import reverse
from rest_framework_simplejwt.tokens import AccessToken

User = get_user_model()


class AuthenticationApiTests(TestCase):
    def setUp(self):
        self.password = "learning-django-2026"
        self.user = User.objects.create_user(
            username="student",
            email="student@example.com",
            password=self.password,
            first_name="Ada",
        )

    def test_register_hashes_password_and_rejects_duplicate_email(self):
        payload = {
            "username": "new-student",
            "email": "new@example.com",
            "password": "a-safe-learning-password",
        }
        response = self.client.post(reverse("users:register"), payload)

        self.assertEqual(response.status_code, 201)
        created = User.objects.get(username="new-student")
        self.assertTrue(created.check_password(payload["password"]))
        self.assertNotIn("password", response.json())

        duplicate = self.client.post(
            reverse("users:register"),
            {**payload, "username": "another", "email": "NEW@example.com"},
        )
        self.assertEqual(duplicate.status_code, 400)

    def test_register_applies_django_password_validators(self):
        response = self.client.post(
            reverse("users:register"),
            {"username": "weak", "email": "weak@example.com", "password": "123"},
        )
        self.assertEqual(response.status_code, 400)
        self.assertIn("password", response.json())

    def test_email_is_unique_at_database_level(self):
        self.assertTrue(User._meta.get_field("email").unique)
        with self.assertRaises(IntegrityError), transaction.atomic():
            User.objects.create_user(
                username="duplicate-email",
                email=self.user.email,
                password="another-safe-password",
            )

    def test_login_returns_custom_jwt_claims(self):
        response = self.client.post(
            reverse("users:login"),
            {"email": self.user.email, "password": self.password},
        )

        self.assertEqual(response.status_code, 200)
        token = AccessToken(response.json()["access"])
        self.assertEqual(token["email"], self.user.email)
        self.assertEqual(token["first_name"], "Ada")
        self.assertIn("groups", token)
        self.assertIn("permissions", token)

    def test_login_rejects_invalid_credentials(self):
        response = self.client.post(
            reverse("users:login"),
            {"email": self.user.email, "password": "wrong-password"},
        )
        self.assertEqual(response.status_code, 401)

    def test_profile_requires_and_accepts_jwt(self):
        anonymous_response = self.client.get(reverse("users:profile"))
        self.assertEqual(anonymous_response.status_code, 401)

        login = self.client.post(
            reverse("users:login"),
            {"email": self.user.email, "password": self.password},
        )
        authenticated_response = self.client.get(
            reverse("users:profile"),
            HTTP_AUTHORIZATION=f"Bearer {login.json()['access']}",
        )
        self.assertEqual(authenticated_response.status_code, 200)
        self.assertEqual(authenticated_response.json()["username"], "student")


class PkceFlowTests(TestCase):
    def test_start_requires_a_configured_client(self):
        response = self.client.get(reverse("users:oauth_start"))
        self.assertEqual(response.status_code, 503)

    @override_settings(OAUTH_CLIENT_ID="educational-client")
    def test_start_stores_session_values_and_redirects_to_authorization(self):
        response = self.client.get(reverse("users:oauth_start"))

        self.assertEqual(response.status_code, 302)
        parsed = urlparse(response.url)
        query = parse_qs(parsed.query)
        self.assertEqual(parsed.path, reverse("oauth2_provider:authorize"))
        self.assertEqual(query["client_id"], ["educational-client"])
        self.assertEqual(query["code_challenge_method"], ["S256"])
        self.assertEqual(query["state"], [self.client.session["oauth_state"]])
        self.assertGreaterEqual(len(self.client.session["oauth_code_verifier"]), 43)

    @override_settings(OAUTH_CLIENT_ID="educational-client")
    def test_callback_rejects_invalid_state_without_contacting_token_endpoint(self):
        session = self.client.session
        session["oauth_state"] = "expected"
        session["oauth_code_verifier"] = "verifier"
        session.save()

        with patch("users.views.requests.post") as post:
            response = self.client.get(
                reverse("users:oauth_callback"),
                {"code": "authorization-code", "state": "unexpected"},
            )

        self.assertEqual(response.status_code, 400)
        post.assert_not_called()

    @override_settings(OAUTH_CLIENT_ID="educational-client")
    @patch("users.views.requests.post")
    def test_callback_exchanges_code_and_clears_one_time_session_values(self, post):
        session = self.client.session
        session["oauth_state"] = "expected"
        session["oauth_code_verifier"] = "verifier"
        session.save()
        post.return_value = Mock(ok=True)
        post.return_value.json.return_value = {"access_token": "oauth-token"}

        response = self.client.get(
            reverse("users:oauth_callback"),
            {"code": "authorization-code", "state": "expected"},
        )

        self.assertEqual(response.status_code, 200)
        self.assertEqual(response.json()["access_token"], "oauth-token")
        self.assertNotIn("oauth_state", self.client.session)
        self.assertNotIn("oauth_code_verifier", self.client.session)
        self.assertEqual(post.call_args.kwargs["timeout"], 10)


class EnsureSuperuserCommandTests(TestCase):
    @patch.dict(
        "os.environ",
        {
            "DJANGO_SUPERUSER_USERNAME": "admin",
            "DJANGO_SUPERUSER_EMAIL": "admin@example.com",
            "DJANGO_SUPERUSER_PASSWORD": "educational-admin-password",
        },
        clear=False,
    )
    def test_command_is_idempotent(self):
        output = StringIO()
        call_command("ensure_superuser", stdout=output)
        call_command("ensure_superuser", stdout=output)

        self.assertEqual(User.objects.filter(username="admin").count(), 1)
        self.assertTrue(User.objects.get(username="admin").is_superuser)
        self.assertIn("ya existe", output.getvalue())
