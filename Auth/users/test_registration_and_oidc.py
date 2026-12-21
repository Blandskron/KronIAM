import json
import os
from time import time
from unittest.mock import patch

import jwt
from cryptography.hazmat.primitives.asymmetric import rsa
from django.contrib.auth.models import User
from django.db import connection
from django.test import override_settings
from rest_framework.test import APITestCase

from users.models import (
    AuditLog,
    Tenant,
    TenantArea,
    TenantGroup,
    TenantGroupPermission,
    TenantIntegration,
    TenantMembership,
    TenantUserGroup,
)


def _make_rsa_jwk_pair():
    private_key = rsa.generate_private_key(public_exponent=65537, key_size=2048)
    jwk_dict = json.loads(jwt.algorithms.RSAAlgorithm.to_jwk(private_key.public_key()))
    jwk_dict["kid"] = "google-test-kid"
    return private_key, {"keys": [jwk_dict]}


class SetupStatusTests(APITestCase):
    def test_existing_standard_account_is_not_first_run(self):
        User.objects.create(username="existing")
        response = self.client.get("/api/users/setup-status/")
        self.assertFalse(response.json()["needs_setup"])

    @override_settings(EMAIL_HOST="")
    @patch.dict(os.environ, GOOGLE_OIDC_CLIENT_ID="  ", EMAIL_HOST="")
    def test_public_uncached_snapshot(self):
        with self.assertNumQueries(1):
            response = self.client.get("/api/users/setup-status/", HTTP_AUTHORIZATION="Bearer expired")
        self.assertEqual(response.status_code, 200)
        self.assertIn("no-store", response["Cache-Control"])
        self.assertEqual(response.json(), {
            "needs_setup": True, "google_login_enabled": False,
            "google_client_id": None, "smtp_configured": False,
        })

    @override_settings(EMAIL_HOST="smtp.invalid")
    @patch.dict(os.environ, GOOGLE_OIDC_CLIENT_ID=" synthetic ", EMAIL_HOST="smtp.invalid")
    def test_configured_snapshot(self):
        User.objects.create(username="synthetic", is_superuser=True)
        response = self.client.get("/api/users/setup-status/")
        self.assertEqual(response.json(), {
            "needs_setup": False, "google_login_enabled": True,
            "google_client_id": "synthetic", "smtp_configured": True,
        })
        self.assertEqual(self.client.post("/api/users/setup-status/").status_code, 405)


class RegistrationAndGoogleOidcTests(APITestCase):
    unmanaged_models = (
        Tenant,
        TenantArea,
        TenantMembership,
        TenantGroup,
        TenantGroupPermission,
        TenantUserGroup,
        TenantIntegration,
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

    def test_registration_password_contract_and_atomic_conflict(self):
        url = "/api/users/register/"
        data = {"email": "account@synthetic.local", "password": "x" * 129}
        self.assertEqual(self.client.post(url, data, format="json").status_code, 400)
        self.assertFalse(User.objects.exists())
        data["password"] = "  Synthetic!9391 secret  "
        result = self.client.post(url, data, format="json")
        self.assertEqual(result.status_code, 201)
        self.assertIn("no-store", result["Cache-Control"])
        self.assertTrue(User.objects.get().check_password(data["password"]))
        credentials = {"username": "account", "password": data["password"]}
        for route in ("login", "session/login"):
            with self.subTest(route=route):
                login = self.client.post(f"/api/users/{route}/", credentials, format="json")
                self.assertEqual(login.status_code, 200)
        data["email"] = data["email"].upper()
        self.assertEqual(self.client.post(url, data, format="json").status_code, 409)
        self.assertEqual(User.objects.count(), 1)
        self.assertEqual(TenantMembership.objects.count(), 1)

    def test_first_registration_bootstraps_admin_and_subsequent_users_are_non_admin(self):
        status_before = self.client.get("/api/users/setup-status/")
        self.assertEqual(status_before.status_code, 200)
        self.assertTrue(status_before.data["needs_setup"])
        self.assertFalse(status_before.data["google_login_enabled"])

        # First registration creates superuser + default workspace + TENANT_ADMIN
        first = self.client.post(
            "/api/users/register/",
            {
                "email": "founder@synthetic.local",
                "password": "StrongFounderPass!234",
                "workspace_name": "Blandskron Demo",
            },
            format="json",
        )
        self.assertEqual(first.status_code, 201)
        self.assertTrue(first.data["is_initial_admin"])
        self.assertTrue(first.data["user"]["is_superuser"])
        self.assertEqual(first.data["user"]["active_role"], "TENANT_ADMIN")
        self.assertIn("access", first.data)
        decoded_first = jwt.decode(first.data["access"], options={"verify_signature": False})
        self.assertEqual(decoded_first["active_role"], "TENANT_ADMIN")
        self.assertEqual(decoded_first["active_tenant_id"], first.data["user"]["active_tenant_id"])
        self.assertIn("roles", decoded_first)
        self.assertIn("tenant_memberships", decoded_first)

        status_after = self.client.get("/api/users/setup-status/")
        self.assertFalse(status_after.data["needs_setup"])

        # Subsequent registration MUST NOT receive admin privileges
        second = self.client.post(
            "/api/users/register/",
            {
                "email": "member@synthetic.local",
                "password": "StrongMemberPass!234",
            },
            format="json",
        )
        self.assertEqual(second.status_code, 201)
        self.assertFalse(second.data["is_initial_admin"])
        self.assertFalse(second.data["user"]["is_superuser"])
        self.assertFalse(second.data["user"]["is_staff"])

        # Duplicate email is rejected with 409
        dup = self.client.post(
            "/api/users/register/",
            {"email": "FOUNDER@synthetic.local", "password": "StrongOtherPass!234"},
            format="json",
        )
        self.assertEqual(dup.status_code, 409)

    @override_settings(EMAIL_HOST="smtp.invalid", PASSWORD_RESET_ORIGIN="https://unconfigured.invalid")
    def test_configured_host_does_not_imply_delivery(self):
        url = "/api/users/password-reset/request/"
        self.assertEqual(self.client.post(url, {"email": "invalid"}).status_code, 400)
        with self.assertNumQueries(0):
            result = self.client.post(url, {"email": "demo@synthetic.local"})
        self.assertEqual(result.status_code, 503)
        self.assertEqual(result.data["code"], "RESET_UNAVAILABLE")

    @override_settings(EMAIL_HOST="")
    def test_password_reset_honestly_reports_missing_smtp(self):
        with patch.dict(os.environ, {}, clear=False):
            os.environ.pop("EMAIL_HOST", None)
            resp = self.client.post(
                "/api/users/password-reset/request/",
                {"email": "nobody@synthetic.local"},
                format="json",
            )
        self.assertEqual(resp.status_code, 503)
        self.assertEqual(resp.data["code"], "SMTP_NOT_CONFIGURED")

    def test_google_oidc_disabled_by_default_and_validates_claims_without_privilege_escalation(self):
        disabled = self.client.post("/api/users/google/login/", {"id_token": "x" * 30}, format="json")
        self.assertEqual(disabled.status_code, 503)
        self.assertEqual(disabled.data["code"], "GOOGLE_LOGIN_DISABLED")

        private_key, jwks = _make_rsa_jwk_pair()
        client_id = "synthetic-google-client.apps.googleusercontent.com"

        def make_token(**claims):
            base = {
                "iss": "https://accounts.google.com",
                "aud": client_id,
                "sub": "google-sub-123",
                "email": "googleuser@synthetic.local",
                "email_verified": True,
                "given_name": "Ana",
                "family_name": "Prueba",
                "exp": int(time()) + 300,
            }
            base.update(claims)
            return jwt.encode(base, private_key, algorithm="RS256", headers={"kid": "google-test-kid"})

        with patch.dict(os.environ, {"GOOGLE_OIDC_CLIENT_ID": client_id}), patch(
            "users.google_oidc._fetch_google_jwks", return_value=jwks
        ):
            with patch("users.google_oidc._fetch_google_jwks", side_effect=TimeoutError("internal")):
                unavailable = self.client.post("/api/users/google/login/", {"id_token": make_token()})
                self.assertEqual(unavailable.status_code, 503)
                self.assertNotIn("internal", str(unavailable.data))
                self.assertFalse(User.objects.exists())
            # Rejects unverified email
            bad_email = self.client.post(
                "/api/users/google/login/",
                {"id_token": make_token(email_verified=False)},
                format="json",
            )
            self.assertEqual(bad_email.status_code, 401)

            # Rejects unauthorized redirect_uri (open redirect)
            bad_redirect = self.client.post(
                "/api/users/google/login/",
                {"id_token": make_token(), "redirect_uri": "https://evil.example/cb"},
                format="json",
            )
            self.assertEqual(bad_redirect.status_code, 401)

            # Valid login creates standard user with NO admin privileges
            ok = self.client.post(
                "/api/users/google/login/",
                {"id_token": make_token(), "redirect_uri": "http://localhost:3000/login"},
                format="json",
            )
            self.assertEqual(ok.status_code, 200)
            self.assertIn("no-store", ok["Cache-Control"])
            self.assertTrue(ok.data["created"])
            self.assertFalse(ok.data["user"]["is_superuser"])
            self.assertFalse(ok.data["user"]["is_staff"])

            # Second login associates existing account without duplicating
            again = self.client.post(
                "/api/users/google/login/",
                {"id_token": make_token()},
                format="json",
            )
            self.assertEqual(again.status_code, 200)
            self.assertFalse(again.data["created"])
            self.assertEqual(User.objects.filter(email="googleuser@synthetic.local").count(), 1)

            path = "/api/users/google/login/"
            collision = self.client.post(path, {"id_token": make_token(sub="different-user")})
            self.assertEqual(collision.status_code, 409)
            self.assertEqual(User.objects.count(), 1)
            cookie = {"id_token": make_token(nonce="verified", email="changed@synthetic.local"),
                      "nonce": "verified", "session_mode": "cookie"}
            self.assertEqual(self.client.post(path, cookie, format="json").status_code, 403)
            origin = {"HTTP_ORIGIN": "http://localhost:3000"}
            invalid = self.client.post(path, {**cookie, "nonce": "different"}, format="json", **origin)
            self.assertEqual(invalid.status_code, 401)
            session = self.client.post(path, cookie, format="json", **origin)
            self.assertEqual(session.status_code, 200)
            self.assertEqual(session.data["user"]["id"], ok.data["user"]["id"])
            self.assertTrue(session.data["authenticated"])
            self.assertTrue(session.cookies["bd_access_token"]["httponly"])
            self.assertTrue(session.cookies["bd_refresh_token"]["httponly"])
            self.assertNotIn("access", session.data)
            self.assertNotIn("refresh", session.data)
            self.assertEqual(self.client.get("/api/users/me/").status_code, 200)
            self.assertEqual(User.objects.count(), 1)
            User.objects.update(is_active=False)
            self.assertEqual(self.client.post(path, cookie, format="json", **origin).status_code, 403)

