from django.contrib.auth.models import User
from django.db import connection
from rest_framework.test import APIClient, APITestCase

from users.cookie_session import ACCESS_COOKIE_NAME, REFRESH_COOKIE_NAME
from users.models import (
    AuditLog,
    Tenant,
    TenantArea,
    TenantGroup,
    TenantGroupPermission,
    TenantMembership,
    TenantUserGroup,
)

PASSWORD = "StrongPass!23456"


class CookieJWTAuthenticationTests(APITestCase):
    """Modo cookie HttpOnly en Auth: /me y logout con cookie, CSRF y Bearer intacto."""

    unmanaged_models = (
        Tenant,
        TenantArea,
        TenantMembership,
        TenantGroup,
        TenantGroupPermission,
        TenantUserGroup,
        AuditLog,
    )

    @classmethod
    def setUpClass(cls):
        with connection.schema_editor() as schema:
            for model in cls.unmanaged_models:
                schema.create_model(model)
        super().setUpClass()

    @classmethod
    def tearDownClass(cls):
        super().tearDownClass()
        with connection.schema_editor() as schema:
            for model in reversed(cls.unmanaged_models):
                schema.delete_model(model)

    def setUp(self):
        tenant = Tenant.objects.create(name="Cookie Org")
        self.user = User.objects.create_user("cookie_user", "cookie@synthetic.local", PASSWORD)
        TenantMembership.objects.create(tenant=tenant, user_id=str(self.user.id), role="USER")
        self.client = APIClient(enforce_csrf_checks=True)

    def cookie_login(self, client=None):
        client = client or self.client
        response = client.post(
            "/api/users/session/login/",
            {"username": "cookie_user", "password": PASSWORD},
            format="json",
        )
        self.assertEqual(response.status_code, 200)
        self.assertIn("no-store", response["Cache-Control"])
        return response

    def csrf_cookie(self):
        return self.client.cookies["csrftoken"].value

    def test_me_accepts_access_cookie_without_authorization_header(self):
        self.cookie_login()

        response = self.client.get("/api/users/me/")

        self.assertEqual(response.status_code, 200)
        self.assertEqual(response.data["username"], "cookie_user")
        self.assertIn("no-store", response["Cache-Control"])

    def test_unsafe_method_with_cookie_requires_csrf_header(self):
        self.cookie_login()

        response = self.client.post("/api/users/session/logout/", {}, format="json")

        self.assertEqual(response.status_code, 403)
        self.assertIn("CSRF", str(response.data["detail"]))
        self.assertEqual(self.client.get("/api/users/me/").status_code, 200)

    def test_unsafe_method_with_cookie_rejects_wrong_csrf_header(self):
        self.cookie_login()

        response = self.client.post(
            "/api/users/session/logout/", {}, format="json", HTTP_X_CSRFTOKEN="x" * 32
        )

        self.assertEqual(response.status_code, 403)

    def test_unsafe_method_with_cookie_rejects_untrusted_origin(self):
        self.cookie_login()

        response = self.client.post(
            "/api/users/session/logout/",
            {},
            format="json",
            HTTP_X_CSRFTOKEN=self.csrf_cookie(),
            HTTP_ORIGIN="http://evil.example",
        )

        self.assertEqual(response.status_code, 403)

    def test_logout_with_csrf_cookie_value_closes_cookie_session(self):
        self.cookie_login()

        response = self.client.post(
            "/api/users/session/logout/", {}, format="json", HTTP_X_CSRFTOKEN=self.csrf_cookie()
        )

        self.assertEqual(response.status_code, 200)
        self.assertEqual(response.cookies[ACCESS_COOKIE_NAME].value, "")
        self.assertIn("no-store", response["Cache-Control"])
        self.assertEqual(response.cookies[REFRESH_COOKIE_NAME].value, "")
        self.assertEqual(self.client.get("/api/users/me/").status_code, 401)
        refresh = self.client.post("/api/users/session/refresh/", {}, format="json")
        self.assertEqual(refresh.status_code, 401)

    def test_masked_csrf_token_from_login_body_is_also_accepted(self):
        login = self.cookie_login()

        response = self.client.post(
            "/api/users/session/logout/",
            {},
            format="json",
            HTTP_X_CSRFTOKEN=login.data["csrf_token"],
        )

        self.assertEqual(response.status_code, 200)

    def test_invalid_access_cookie_is_anonymous_and_does_not_block_login(self):
        self.client.cookies[ACCESS_COOKIE_NAME] = "not-a-jwt"

        self.assertEqual(self.client.get("/api/users/me/").status_code, 401)
        self.cookie_login()
        self.assertEqual(self.client.get("/api/users/me/").status_code, 200)

    def test_invalid_refresh_cookie_requires_new_session(self):
        self.client.cookies[REFRESH_COOKIE_NAME] = "invalid"
        response = self.client.post("/api/users/session/refresh/", {}, format="json")
        self.assertEqual(response.status_code, 401)
        self.assertIn("no-store", response["Cache-Control"])

    def test_refresh_with_valid_access_cookie_does_not_require_csrf(self):
        self.cookie_login()

        response = self.client.post("/api/users/session/refresh/", {}, format="json")

        self.assertEqual(response.status_code, 200)
        self.assertTrue(response.cookies[ACCESS_COOKIE_NAME]["httponly"])

    def test_bearer_flow_is_unchanged_and_needs_no_csrf(self):
        bearer_client = APIClient(enforce_csrf_checks=True)
        login = bearer_client.post(
            "/api/users/login/", {"username": "cookie_user", "password": PASSWORD}, format="json"
        )
        self.assertEqual(login.status_code, 200)
        self.assertIn("no-store", login["Cache-Control"])
        bearer_client.credentials(HTTP_AUTHORIZATION=f"Bearer {login.data['access']}")

        self.assertEqual(bearer_client.get("/api/users/me/").status_code, 200)
        logout = bearer_client.post(
            "/api/users/logout/", {"refresh": login.data["refresh"]}, format="json"
        )
        self.assertEqual(logout.status_code, 205)

    def test_explicit_authorization_header_wins_over_cookie(self):
        self.cookie_login()

        response = self.client.get("/api/users/me/", HTTP_AUTHORIZATION="Bearer invalid")

        self.assertEqual(response.status_code, 401)

    def test_unauthenticated_response_keeps_bearer_challenge(self):
        response = self.client.get("/api/users/me/")

        self.assertEqual(response.status_code, 401)
        self.assertIn("Bearer", response["WWW-Authenticate"])
