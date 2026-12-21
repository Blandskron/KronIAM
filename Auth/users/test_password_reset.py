from datetime import datetime, timedelta
from unittest.mock import patch
from urllib.parse import parse_qsl, urlsplit

from django.contrib.auth.models import User
from django.contrib.auth.tokens import default_token_generator
from django.core import mail
from django.test import override_settings
from rest_framework.test import APITestCase
from rest_framework_simplejwt.tokens import RefreshToken


@override_settings(EMAIL_HOST="smtp.invalid", EMAIL_BACKEND="django.core.mail.backends.locmem.EmailBackend",
                   PASSWORD_RESET_ORIGIN="http://localhost:3000", CORS_ALLOWED_ORIGINS=["http://localhost:3000"])
class PasswordRecoveryTests(APITestCase):
    request_url = "/api/users/password-reset/request/"
    confirm_url = "/api/users/password-reset/confirm/"

    def setUp(self):
        self.user = User.objects.create_user("synthetic", "test@synthetic.invalid", "Original!9867")

    def request_link(self):
        response = self.client.post(self.request_url, {"email": self.user.email.upper()})
        self.assertEqual(response.status_code, 202)
        self.assertIn("no-store", response["Cache-Control"])
        self.assertEqual(mail.outbox[0].to, [self.user.email])
        link = next(line for line in mail.outbox[0].body.splitlines() if line.startswith("http"))
        self.assertTrue(link.startswith("http://localhost:3000/login#"))
        return dict(parse_qsl(urlsplit(link).fragment))

    def test_one_use_reset_preserves_spaces_and_revokes_refresh(self):
        refresh = str(RefreshToken.for_user(self.user))
        data = self.request_link()
        password = "  Different Phrase@9182  "
        self.assertEqual(self.client.post(self.confirm_url, {**data, "new_password": "short"}).status_code, 400)
        data["new_password"] = password
        self.assertEqual(self.client.post(self.confirm_url, data).status_code, 200)
        self.assertEqual(self.client.post(self.confirm_url, data).status_code, 400)
        self.user.refresh_from_db()
        self.assertTrue(self.user.check_password(password))
        self.assertEqual(self.client.post("/api/users/token/refresh/", {"refresh": refresh}).status_code, 401)

    def test_expired_link(self):
        data = self.request_link()
        with patch.object(default_token_generator, "_now", return_value=datetime.now() + timedelta(hours=1)):
            result = self.client.post(self.confirm_url, {**data, "new_password": "Another!Phrase82"})
        self.assertEqual(result.status_code, 400)
        self.assertEqual(result.data["code"], "INVALID_LINK")

    def test_generic_response_for_unknown_inactive_or_duplicate_email(self):
        unknown = self.client.post(self.request_url, {"email": "missing@synthetic.invalid"})
        self.assertEqual(unknown.status_code, 202)
        self.user.is_active = False
        self.user.save()
        self.assertEqual(self.client.post(self.request_url, {"email": self.user.email}).data, unknown.data)
        self.user.is_active = True
        self.user.save()
        User.objects.create_user("another", self.user.email, "Another!Phrase82")
        self.assertEqual(self.client.post(self.request_url, {"email": self.user.email}).data, unknown.data)
        self.assertEqual(len(mail.outbox), 0)

    @patch("users.password_reset.send_mail", side_effect=TimeoutError())
    def test_delivery_error_and_limit(self, deliver):
        for _ in range(3):
            self.assertEqual(self.client.post(self.request_url, {"email": self.user.email}).status_code, 202)
        rejected = self.client.post(self.request_url, {"email": self.user.email})
        self.assertEqual(rejected.status_code, 429)
        self.assertIn("Retry-After", rejected)
        self.assertEqual(deliver.call_count, 3)
