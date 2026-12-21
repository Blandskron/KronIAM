"""Regression tests for the auth audit (see backend/auth/AUDIT.md, AUTH-P0/P1 items)."""

from datetime import timedelta
from io import BytesIO
from unittest.mock import patch

import jwt
import pyotp
from django.conf import settings
from django.contrib.auth import get_user_model
from django.core.cache import cache
from django.core.files.uploadedfile import SimpleUploadedFile
from django.test import RequestFactory, TestCase, override_settings
from django.utils import timezone
from PIL import Image
from rest_framework.test import APIClient
from rest_framework_simplejwt.tokens import RefreshToken

from apps.rbac.models import MembershipRole
from apps.security.models import MfaDevice, MfaRecoveryCode, PasswordResetToken, SigningKey
from apps.security.services import (
    _fernet,
    create_password_reset_token,
    generate_recovery_codes,
    issue_client_credentials_token,
    password_reset_code_hash,
)
from apps.sessions.models import UserSession
from apps.shared.legacy import LEGACY_JWT_AUDIENCE, LEGACY_JWT_ISSUER, LEGACY_SIGNING_KEY_ENCRYPTION_SALT
from apps.shared.network import client_ip
from apps.tenants.entitlements import entitlements_for_tenant
from apps.tenants.models import Tenant, TenantMembership, TenantOperationalRuntime
from apps.tenants.services import _describe_sync_failure, create_owned_tenant

PASSWORD = "a-very-safe-password-123"
NEW_PASSWORD = "another-very-safe-password-456"


def make_verified_user(email, password=PASSWORD):
    user = get_user_model().objects.create_user(username=email, email=email, password=password)
    user.profile.email_verified_at = timezone.now()
    user.profile.save(update_fields=["email_verified_at", "updated_at"])
    return user


class IsolatedThrottleTestCase(TestCase):
    """Throttle counters live in the cache: never leak them into other suites."""

    def setUp(self):
        super().setUp()
        cache.clear()

    def tearDown(self):
        cache.clear()
        super().tearDown()


def login(client, email, password=PASSWORD, **extra):
    return client.post("/api/v1/auth/login/", {"email": email, "password": password, **extra}, format="json")


class PasswordResetHardeningTests(IsolatedThrottleTestCase):
    def setUp(self):
        super().setUp()
        self.user = make_verified_user("reset-owner@example.com")
        self.client = APIClient()

    def _reset(self, email, code, password=NEW_PASSWORD):
        return self.client.post(
            "/api/v1/auth/password/reset/",
            {"email": email, "token": code, "new_password": password},
            format="json",
        )

    def test_code_is_bound_to_the_requesting_account(self):
        code = create_password_reset_token(self.user)
        other = make_verified_user("reset-other@example.com")
        response = self._reset(other.email, code)
        self.assertEqual(response.status_code, 400)
        self.assertFalse(get_user_model().objects.get(pk=self.user.pk).check_password(NEW_PASSWORD))

    def test_email_is_required(self):
        code = create_password_reset_token(self.user)
        response = self.client.post("/api/v1/auth/password/reset/", {"token": code, "new_password": NEW_PASSWORD}, format="json")
        self.assertEqual(response.status_code, 400)

    @override_settings(PASSWORD_RESET_MAX_ATTEMPTS=3)
    def test_code_is_burned_after_max_failed_attempts(self):
        code = create_password_reset_token(self.user)
        wrong = "000-000" if code != "000-000" else "111-111"
        for _ in range(3):
            self.assertEqual(self._reset(self.user.email, wrong).status_code, 400)
        reset = PasswordResetToken.objects.get(user=self.user)
        self.assertEqual(reset.failed_attempts, 3)
        self.assertIsNotNone(reset.used_at)
        self.assertEqual(self._reset(self.user.email, code).status_code, 400)

    def test_valid_code_resets_password_once_and_revokes_sessions(self):
        session_login = login(APIClient(), self.user.email)
        access = session_login.data["data"]["access"]
        code = create_password_reset_token(self.user)
        with patch("apps.security.serializers.revoke_user_tokens") as revoke:
            response = self._reset(self.user.email, code.replace("-", ""))
        self.assertEqual(response.status_code, 200, response.json())
        revoke.assert_called_once_with(self.user.pk)
        self.assertTrue(get_user_model().objects.get(pk=self.user.pk).check_password(NEW_PASSWORD))
        self.assertFalse(UserSession.objects.filter(user=self.user, status=UserSession.Status.ACTIVE).exists())
        stale = APIClient()
        stale.credentials(HTTP_AUTHORIZATION=f"Bearer {access}")
        self.assertEqual(stale.get("/api/v1/auth/me/").status_code, 401)
        self.assertEqual(self._reset(self.user.email, code, password="yet-another-safe-password-789").status_code, 400)

    def test_identical_codes_for_different_accounts_do_not_collide(self):
        other = make_verified_user("reset-collision@example.com")
        with patch("apps.security.services.secrets.randbelow", return_value=123):
            first = create_password_reset_token(self.user)
            second = create_password_reset_token(other)
        self.assertEqual(first, second)
        self.assertNotEqual(
            password_reset_code_hash(self.user.pk, first), password_reset_code_hash(other.pk, second)
        )

    def test_new_code_supersedes_the_previous_one(self):
        old = create_password_reset_token(self.user)
        cache.clear()
        create_password_reset_token(self.user)
        self.assertEqual(PasswordResetToken.objects.filter(user=self.user, used_at__isnull=True).count(), 1)
        self.assertEqual(self._reset(self.user.email, old).status_code, 400)


class ThrottleIdentityTests(IsolatedThrottleTestCase):
    def test_forwarded_for_is_ignored_without_trusted_proxies(self):
        request = RequestFactory().get("/", REMOTE_ADDR="10.0.0.5", HTTP_X_FORWARDED_FOR="1.2.3.4")
        self.assertEqual(client_ip(request), "10.0.0.5")
        self.assertEqual(settings.REST_FRAMEWORK["NUM_PROXIES"], 0)

    @override_settings(TRUSTED_PROXY_COUNT=1)
    def test_only_the_trusted_hop_is_used_behind_a_proxy(self):
        request = RequestFactory().get("/", REMOTE_ADDR="10.0.0.5", HTTP_X_FORWARDED_FOR="9.9.9.9, 1.2.3.4")
        self.assertEqual(client_ip(request), "1.2.3.4")
        forged = RequestFactory().get("/", REMOTE_ADDR="10.0.0.5", HTTP_X_FORWARDED_FOR="not-an-ip")
        self.assertEqual(client_ip(forged), "10.0.0.5")

    def test_rotating_forwarded_for_does_not_bypass_login_throttle(self):
        client = APIClient()
        statuses = [
            client.post(
                "/api/v1/auth/login/",
                {"email": "nobody@example.com", "password": "wrong-password"},
                format="json",
                HTTP_X_FORWARDED_FOR=f"198.51.100.{attempt}",
            ).status_code
            for attempt in range(12)
        ]
        self.assertIn(429, statuses)


class SubscriptionAndWorkspaceStateTests(IsolatedThrottleTestCase):
    def setUp(self):
        super().setUp()
        self.owner = make_verified_user("billing-owner@example.com")
        self.tenant, self.membership = create_owned_tenant(self.owner, "Billing Co")
        self.client = APIClient()
        self.client.force_authenticate(self.owner, {"tenant_id": str(self.tenant.pk), "amr": "mfa"})

    def test_tenant_owner_cannot_self_upgrade_plan(self):
        response = self.client.post(
            f"/api/v1/tenants/{self.tenant.pk}/subscription/activate/",
            {"plan": "enterprise"},
            format="json",
            HTTP_X_TENANT_ID=str(self.tenant.pk),
        )
        self.assertEqual(response.status_code, 403)
        self.tenant.refresh_from_db()
        self.assertEqual(self.tenant.plan, Tenant.Plan.FREE)

    def test_platform_admin_must_send_a_known_plan(self):
        admin = make_verified_user("platform-admin@example.com")
        admin.is_superuser = True
        admin.save(update_fields=["is_superuser"])
        client = APIClient()
        client.force_authenticate(admin, {"amr": "mfa"})
        response = client.post(f"/api/v1/tenants/{self.tenant.pk}/subscription/activate/", {"plan": "unlimited"}, format="json")
        self.assertEqual(response.status_code, 400)
        with patch("apps.tenants.views.activate_subscription") as activate:
            response = client.post(f"/api/v1/tenants/{self.tenant.pk}/subscription/activate/", {"plan": "pro"}, format="json")
        self.assertEqual(response.status_code, 200, response.json())
        activate.assert_called_once()

    def test_revoked_member_no_longer_lists_the_workspace(self):
        member = make_verified_user("former-member@example.com")
        TenantMembership.objects.create(user=member, tenant=self.tenant, status=TenantMembership.Status.REVOKED)
        client = APIClient()
        client.force_authenticate(member, {"amr": "pwd"})
        response = client.get("/api/v1/tenants/")
        self.assertEqual(response.status_code, 200)
        self.assertEqual(response.json()["data"], [])

    def test_unknown_member_id_returns_404(self):
        for membership_id in ("999999", "abc"):
            response = self.client.patch(
                f"/api/v1/tenants/{self.tenant.pk}/members/{membership_id}/",
                {"status": "active"},
                format="json",
                HTTP_X_TENANT_ID=str(self.tenant.pk),
            )
            self.assertEqual(response.status_code, 404, membership_id)

    def test_pending_purge_workspace_loses_entitlements_and_cannot_self_reactivate(self):
        self.tenant.status = Tenant.Status.PENDING_PURGE
        self.tenant.save(update_fields=["status", "updated_at"])
        self.assertEqual(entitlements_for_tenant(self.tenant), [])
        response = self.client.post(f"/api/v1/tenants/{self.tenant.pk}/activate/", HTTP_X_TENANT_ID=str(self.tenant.pk))
        self.assertEqual(response.status_code, 403)
        self.tenant.refresh_from_db()
        self.assertEqual(self.tenant.status, Tenant.Status.PENDING_PURGE)

    def test_runtime_failures_do_not_leak_internal_endpoints(self):
        import requests

        error = requests.ConnectionError("HTTPConnectionPool(host='kronflow-operational', port=8001): refused")
        self.assertEqual(_describe_sync_failure(error), "operational_ConnectionError")
        with patch("apps.tenants.services.requests.post", side_effect=error):
            response = self.client.post(
                f"/api/v1/tenants/{self.tenant.pk}/runtime/provision/", HTTP_X_TENANT_ID=str(self.tenant.pk)
            )
        self.assertEqual(response.status_code, 502)
        self.assertNotIn("kronflow-operational", response.content.decode())
        runtime = TenantOperationalRuntime.objects.get(tenant=self.tenant)
        self.assertNotIn("kronflow-operational", runtime.last_error)

    def test_role_assignment_revokes_member_tokens(self):
        member = make_verified_user("role-member@example.com")
        membership = TenantMembership.objects.create(user=member, tenant=self.tenant, status=TenantMembership.Status.ACTIVE)
        MembershipRole.objects.create(membership=membership, role=self.tenant.roles.get(code="VIEWER"))
        with patch("apps.rbac.views.revoke_user_tokens") as revoke:
            response = self.client.post(
                "/api/v1/rbac/membership-roles/assign/",
                {"membership_id": membership.pk, "role_code": "MANAGER"},
                format="json",
                HTTP_X_TENANT_ID=str(self.tenant.pk),
            )
        self.assertEqual(response.status_code, 200, response.json())
        revoke.assert_called_once_with(member.pk)


class MfaHardeningTests(IsolatedThrottleTestCase):
    def setUp(self):
        super().setUp()
        self.user = make_verified_user("mfa-user@example.com")
        self.device = MfaDevice.objects.create(user=self.user, secret=pyotp.random_base32(), confirmed_at=timezone.now())
        self.user.profile.mfa_enabled = True
        self.user.profile.save(update_fields=["mfa_enabled", "updated_at"])

    def test_enabled_factor_cannot_be_replaced_by_setup(self):
        client = APIClient()
        client.force_authenticate(self.user, {"amr": "mfa"})
        response = client.post("/api/v1/auth/mfa/setup/")
        self.assertEqual(response.status_code, 409)
        self.device.refresh_from_db()
        self.assertIsNotNone(self.device.confirmed_at)

    def test_totp_code_cannot_be_replayed(self):
        code = pyotp.TOTP(self.device.secret).now()
        self.assertEqual(login(APIClient(), self.user.email, mfa_code=code).status_code, 200)
        self.assertEqual(login(APIClient(), self.user.email, mfa_code=code).status_code, 400)

    def test_recovery_code_signs_in_exactly_once(self):
        codes = generate_recovery_codes(self.user)
        first = login(APIClient(), self.user.email, mfa_code=codes[0].lower())
        self.assertEqual(first.status_code, 200, first.json())
        self.assertEqual(first.data["data"]["onboarding_required"], True)
        self.assertEqual(login(APIClient(), self.user.email, mfa_code=codes[0]).status_code, 400)
        self.assertEqual(MfaRecoveryCode.objects.filter(user=self.user, used_at__isnull=False).count(), 1)


class RenameCompatibilityTests(IsolatedThrottleTestCase):
    def setUp(self):
        super().setUp()
        self.user = make_verified_user("legacy-session@example.com")
        self.tenant, self.membership = create_owned_tenant(self.user, "Legacy Co")

    def test_refresh_token_minted_with_pre_rename_issuer_is_accepted_and_upgraded(self):
        response = login(APIClient(), self.user.email)
        refresh = RefreshToken(response.data["data"]["refresh"])
        payload = dict(refresh.payload)
        payload.update({"iss": LEGACY_JWT_ISSUER, "aud": LEGACY_JWT_AUDIENCE})
        legacy = jwt.encode(payload, settings.SIMPLE_JWT["SIGNING_KEY"], algorithm="RS256")
        refreshed = APIClient().post("/api/v1/auth/refresh/", {"refresh": legacy}, format="json")
        self.assertEqual(refreshed.status_code, 200, refreshed.json())
        access = jwt.decode(refreshed.json()["data"]["access"], options={"verify_signature": False})
        self.assertEqual(access["iss"], settings.SIMPLE_JWT["ISSUER"])
        self.assertEqual(access["aud"], settings.SIMPLE_JWT["AUDIENCE"])

    @override_settings(JWT_LEGACY_ISSUERS=[], JWT_LEGACY_AUDIENCES=[])
    def test_legacy_issuer_is_rejected_once_transition_is_closed(self):
        response = login(APIClient(), self.user.email)
        payload = dict(RefreshToken(response.data["data"]["refresh"]).payload)
        payload.update({"iss": LEGACY_JWT_ISSUER, "aud": LEGACY_JWT_AUDIENCE})
        legacy = jwt.encode(payload, settings.SIMPLE_JWT["SIGNING_KEY"], algorithm="RS256")
        self.assertEqual(APIClient().post("/api/v1/auth/refresh/", {"refresh": legacy}, format="json").status_code, 401)

    def test_signing_key_encrypted_with_legacy_salt_still_signs_and_is_reencrypted(self):
        from apps.security.services import create_signing_key, decrypt_private_key
        from apps.security.models import ServiceAccount
        from apps.security.services import create_service_account

        key = create_signing_key(kid="legacy-kid")
        plaintext = decrypt_private_key(key.encrypted_private_key)
        legacy_ciphertext = _fernet(LEGACY_SIGNING_KEY_ENCRYPTION_SALT).encrypt(plaintext.encode()).decode()
        SigningKey.objects.filter(pk=key.pk).update(encrypted_private_key=legacy_ciphertext)
        SigningKey.objects.exclude(pk=key.pk).delete()
        account = create_service_account("legacy-signer", scopes=["users.read"])
        token = issue_client_credentials_token(account.client_id, account.plain_client_secret, ["users.read"])
        self.assertEqual(jwt.get_unverified_header(token)["kid"], "legacy-kid")
        key.refresh_from_db()
        self.assertNotEqual(key.encrypted_private_key, legacy_ciphertext)
        self.assertEqual(decrypt_private_key(key.encrypted_private_key), plaintext)
        self.assertTrue(ServiceAccount.objects.filter(pk=account.pk).exists())


class ObservabilityAndInputTests(IsolatedThrottleTestCase):
    def test_error_detail_is_readable_text_not_a_python_repr(self):
        response = APIClient().post("/api/v1/auth/login/", {"email": "not-an-email"}, format="json")
        self.assertEqual(response.status_code, 400)
        body = response.json()
        self.assertNotIn("ErrorDetail", body["detail"])
        self.assertNotIn("{", body["detail"])
        self.assertTrue(any(error["field"] == "password" for error in body["errors"]))
        rejected = APIClient().get("/api/v1/auth/me/", HTTP_AUTHORIZATION="Bearer not-a-jwt")
        self.assertEqual(rejected.status_code, 401)
        self.assertNotIn("ErrorDetail", rejected.json()["detail"])

    def test_injected_request_id_is_replaced(self):
        response = APIClient().get("/healthz/", HTTP_X_REQUEST_ID="evil\r\nSet-Cookie: x=1")
        self.assertNotIn("\n", response["X-Request-ID"])
        self.assertNotEqual(response["X-Request-ID"], "evil\r\nSet-Cookie: x=1")
        kept = APIClient().get("/healthz/", HTTP_X_REQUEST_ID="req-123.abc")
        self.assertEqual(kept["X-Request-ID"], "req-123.abc")

    def test_readiness_checks_the_database(self):
        response = APIClient().get("/readyz/")
        self.assertEqual(response.status_code, 200)
        self.assertEqual(response.json()["checks"]["database"], "ok")

    def test_oversized_image_dimensions_are_rejected(self):
        user = make_verified_user("avatar-user@example.com")
        client = APIClient()
        client.force_authenticate(user, {"amr": "pwd"})
        buffer = BytesIO()
        Image.new("1", (6000, 6000)).save(buffer, format="PNG")
        upload = SimpleUploadedFile("huge.png", buffer.getvalue(), content_type="image/png")
        response = client.post("/api/v1/auth/profile/avatar/", {"image": upload}, format="multipart")
        self.assertEqual(response.status_code, 400)

    def test_revoked_session_token_is_reported_inactive_by_introspection(self):
        from apps.security.services import introspect_token

        user = make_verified_user("introspect-user@example.com")
        response = login(APIClient(), user.email)
        access = response.data["data"]["access"]
        UserSession.objects.filter(user=user).update(status=UserSession.Status.REVOKED, revoked_at=timezone.now() - timedelta(seconds=1))
        self.assertEqual(introspect_token(access), {"active": False, "reason": "session_inactive"})
