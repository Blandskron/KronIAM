"""Endpoint contract tests for the auth audit (backend/auth/AUDIT.md, section 4).

The first two tests walk the live OpenAPI schema, so a new endpoint cannot ship without
being classified as public or protected, and tenant-scoped routes are checked against a
member of another tenant. The remaining tests cover the happy paths that the rest of the
suite did not exercise over HTTP.
"""

from unittest.mock import patch

from django.core.cache import cache
from django.utils import timezone
from drf_spectacular.generators import SchemaGenerator
from rest_framework.test import APIClient

from apps.audit.models import AuditLog
from apps.rbac.models import MembershipRole, Permission, TenantRole
from apps.security.models import APIKey, ServiceAccount, SigningKey
from apps.security.services import get_active_signing_key
from apps.sessions.models import UserSession
from apps.shared.test_audit_hardening import PASSWORD, IsolatedThrottleTestCase, login, make_verified_user
from apps.tenants.models import Tenant, TenantInvitation, TenantMembership
from apps.tenants.services import create_owned_tenant

# Operations that must answer without a bearer token. Every one of them is either
# discovery (options, jwks, csrf, privacy notice) or authenticates with something other
# than a session JWT (credentials, signed one-time tokens, invitation tokens).
PUBLIC_OPERATIONS = {
    "GET /api/v1/auth/options/",
    "GET /api/v1/auth/jwks/",
    "POST /api/v1/auth/login/",
    "POST /api/v1/auth/google/",
    "POST /api/v1/auth/signup/",
    "POST /api/v1/auth/signup/complete/",
    "POST /api/v1/auth/verify/",
    "POST /api/v1/auth/client-credentials/",
    "POST /api/v1/auth/password/forgot/",
    "POST /api/v1/auth/password/reset/",
    "POST /api/v1/auth/email/confirm/",
    "GET /api/v1/contact/csrf/",
    "POST /api/v1/contact/messages/",
    "GET /api/v1/tenants/invitations/preview/",
    "POST /api/v1/tenants/invitations/accept/",
    "POST /api/v1/tenants/invitations/reject/",
    "GET /api/v1/tenants/privacy-profile/{slug}/",
}

HTTP_METHODS = ("get", "post", "put", "patch", "delete")


def schema_operations():
    schema = SchemaGenerator().get_schema(request=None, public=True)
    for path, item in schema["paths"].items():
        for method in item:
            if method in HTTP_METHODS:
                yield method, path


def fill(path, tenant):
    return (
        path.replace("{id}", str(tenant.pk))
        .replace("{slug}", tenant.slug)
        .replace("{membership_id}", "999999")
        .replace("{invitation_id}", "999999")
    )


class TenantFixtureMixin:
    def make_tenant(self, email, name, plan=Tenant.Plan.ENTERPRISE):
        owner = make_verified_user(email)
        tenant, membership = create_owned_tenant(owner, name)
        tenant.plan = plan
        tenant.save(update_fields=["plan"])
        return owner, tenant, membership

    def client_for(self, user, tenant=None, amr="mfa"):
        client = APIClient()
        claims = {"amr": amr}
        if tenant is not None:
            claims["tenant_id"] = str(tenant.pk)
            client.credentials(HTTP_X_TENANT_ID=str(tenant.pk))
        client.force_authenticate(user, claims)
        return client


class SchemaWideAccessTests(TenantFixtureMixin, IsolatedThrottleTestCase):
    def test_only_declared_public_operations_answer_anonymous_requests(self):
        owner, tenant, _ = self.make_tenant("schema-owner@example.com", "Schema Co")
        open_operations, protected = set(), 0
        for method, path in schema_operations():
            cache.clear()
            response = getattr(APIClient(), method)(fill(path, tenant), {}, format="json")
            key = f"{method.upper()} {path}"
            if response.status_code == 401:
                protected += 1
            else:
                self.assertLess(response.status_code, 500, key)
                open_operations.add(key)
        self.assertEqual(open_operations, PUBLIC_OPERATIONS)
        self.assertGreaterEqual(protected, 70)

    def test_members_of_another_tenant_never_reach_tenant_scoped_routes(self):
        _owner, tenant, _ = self.make_tenant("victim-owner@example.com", "Victim Co")
        outsider, other, _ = self.make_tenant("outsider-owner@example.com", "Outsider Co")
        checked = 0
        for method, path in schema_operations():
            if not path.startswith("/api/v1/tenants/{id}/"):
                continue
            cache.clear()
            client = self.client_for(outsider, other)
            response = getattr(client, method)(fill(path, tenant), {}, format="json")
            key = f"{method.upper()} {path}"
            self.assertFalse(200 <= response.status_code < 300, key)
            self.assertLess(response.status_code, 500, key)
            checked += 1
        self.assertGreaterEqual(checked, 20)
        tenant.refresh_from_db()
        self.assertEqual(tenant.status, Tenant.Status.ACTIVE)
        self.assertEqual(tenant.plan, Tenant.Plan.ENTERPRISE)


class TenantAdministrationTests(TenantFixtureMixin, IsolatedThrottleTestCase):
    def setUp(self):
        super().setUp()
        self.owner, self.tenant, self.membership = self.make_tenant("admin-owner@example.com", "Admin Co")
        self.client = self.client_for(self.owner, self.tenant)

    def test_owner_reads_workspace_members_invitations_and_runtime(self):
        base = f"/api/v1/tenants/{self.tenant.pk}"
        detail = self.client.get(f"{base}/")
        self.assertEqual(detail.status_code, 200)
        self.assertEqual(detail.json()["data"]["id"], self.tenant.pk)
        members = self.client.get(f"{base}/members/")
        self.assertEqual(members.status_code, 200)
        self.assertIn(self.owner.email, str(members.json()["data"]))
        self.assertEqual(self.client.get(f"{base}/invitations/").status_code, 200)
        self.assertEqual(self.client.get(f"{base}/runtime/").status_code, 200)

    def test_invitation_can_be_issued_and_revoked(self):
        base = f"/api/v1/tenants/{self.tenant.pk}"
        invited = self.client.post(f"{base}/invite/", {"email": "new-member@example.com"}, format="json")
        self.assertIn(invited.status_code, (200, 201), invited.content)
        invitation = TenantInvitation.objects.get(tenant=self.tenant, email="new-member@example.com")
        revoked = self.client.post(f"{base}/invitations/{invitation.pk}/revoke/")
        self.assertEqual(revoked.status_code, 200, revoked.content)
        invitation.refresh_from_db()
        self.assertEqual(invitation.status, TenantInvitation.Status.REVOKED)

    def test_rbac_catalog_and_roles_are_readable_and_custom_roles_editable(self):
        permissions = self.client.get("/api/v1/rbac/permissions/")
        self.assertEqual(permissions.status_code, 200)
        permission = Permission.objects.first()
        self.assertEqual(self.client.get(f"/api/v1/rbac/permissions/{permission.pk}/").status_code, 200)
        self.assertEqual(self.client.get("/api/v1/rbac/roles/").status_code, 200)
        created = self.client.post(
            "/api/v1/rbac/roles/",
            {"tenant": self.tenant.pk, "code": "AUDITOR", "name": "Auditor"},
            format="json",
        )
        self.assertIn(created.status_code, (200, 201), created.content)
        role = TenantRole.objects.get(tenant=self.tenant, code="AUDITOR")
        self.assertEqual(self.client.get(f"/api/v1/rbac/roles/{role.pk}/").status_code, 200)
        updated = self.client.put(
            f"/api/v1/rbac/roles/{role.pk}/",
            {"tenant": self.tenant.pk, "code": "AUDITOR", "name": "Auditoria"},
            format="json",
        )
        self.assertEqual(updated.status_code, 200, updated.content)
        role.refresh_from_db()
        self.assertEqual(role.name, "Auditoria")

    def test_member_role_change_and_removal(self):
        member = make_verified_user("team-member@example.com")
        membership = TenantMembership.objects.create(
            user=member, tenant=self.tenant, status=TenantMembership.Status.ACTIVE, joined_at=timezone.now()
        )
        MembershipRole.objects.create(membership=membership, role=TenantRole.objects.get(tenant=self.tenant, code="VIEWER"))
        base = f"/api/v1/tenants/{self.tenant.pk}/members"

        with patch("apps.tenants.views.revoke_user_tokens") as revoke:
            changed = self.client.patch(f"{base}/{membership.pk}/", {"role_codes": ["VIEWER"]}, format="json")
        self.assertEqual(changed.status_code, 200, changed.content)
        revoke.assert_called_once_with(member.pk)

        self_removal = self.client.delete(f"{base}/{self.membership.pk}/")
        self.assertEqual(self_removal.status_code, 400)

        removed = self.client.delete(f"{base}/{membership.pk}/")
        self.assertEqual(removed.status_code, 200, removed.content)
        membership.refresh_from_db()
        self.assertEqual(membership.status, TenantMembership.Status.REVOKED)
        outsider_now = self.client_for(member, self.tenant, amr="pwd")
        self.assertIn(outsider_now.get(f"/api/v1/tenants/{self.tenant.pk}/").status_code, (403, 404))

    def test_workspace_suspend_and_reactivate(self):
        base = f"/api/v1/tenants/{self.tenant.pk}"
        with patch("apps.tenants.views.stop_workspace") as stop:
            suspended = self.client.post(f"{base}/suspend/")
        self.assertEqual(suspended.status_code, 200, suspended.content)
        stop.assert_called_once()
        self.tenant.refresh_from_db()
        self.assertEqual(self.tenant.status, Tenant.Status.SUSPENDED)
        with patch("apps.tenants.views.sync_operational_runtime_status"):
            reactivated = self.client.post(f"{base}/activate/")
        self.assertEqual(reactivated.status_code, 200, reactivated.content)
        self.tenant.refresh_from_db()
        self.assertEqual(self.tenant.status, Tenant.Status.ACTIVE)

    def test_api_key_lifecycle(self):
        created = self.client.post("/api/v1/security/api-keys/", {"name": "crm-sync", "scopes": []}, format="json")
        self.assertEqual(created.status_code, 201, created.content)
        key_id = created.json()["data"]["id"]
        self.assertTrue(created.json()["data"]["key"])
        listed = self.client.get("/api/v1/security/api-keys/")
        self.assertEqual(listed.status_code, 200)
        self.assertNotIn(created.json()["data"]["key"], listed.content.decode())
        self.assertEqual(self.client.get(f"/api/v1/security/api-keys/{key_id}/").status_code, 200)
        rotated = self.client.post(f"/api/v1/security/api-keys/{key_id}/rotate/")
        self.assertEqual(rotated.status_code, 201, rotated.content)
        new_id = rotated.json()["data"]["id"]
        revoked = self.client.post(f"/api/v1/security/api-keys/{new_id}/revoke/")
        self.assertEqual(revoked.status_code, 200, revoked.content)
        self.assertEqual(APIKey.objects.get(pk=new_id).status, APIKey.Status.REVOKED)

    def test_api_keys_require_mfa_session(self):
        client = self.client_for(self.owner, self.tenant, amr="pwd")
        self.assertEqual(client.get("/api/v1/security/api-keys/").status_code, 403)

    def test_audit_log_entries_are_retrievable_by_tenant_admin(self):
        self.client.post(f"/api/v1/tenants/{self.tenant.pk}/invite/", {"email": "audit-me@example.com"}, format="json")
        listed = self.client.get("/api/v1/audit/")
        self.assertEqual(listed.status_code, 200)
        entry = AuditLog.objects.filter(tenant=self.tenant).first()
        self.assertIsNotNone(entry)
        self.assertEqual(self.client.get(f"/api/v1/audit/{entry.pk}/").status_code, 200)


class SessionAndAccountTests(TenantFixtureMixin, IsolatedThrottleTestCase):
    def setUp(self):
        super().setUp()
        self.user, self.tenant, _ = self.make_tenant("session-owner@example.com", "Session Co")

    def bearer(self, tokens):
        client = APIClient()
        client.credentials(HTTP_AUTHORIZATION=f"Bearer {tokens['access']}")
        return client

    def real_login(self):
        response = login(APIClient(), self.user.email, PASSWORD)
        self.assertEqual(response.status_code, 200, response.content)
        return response.json()["data"]

    def test_sessions_can_be_listed_inspected_and_revoked(self):
        tokens = self.real_login()
        client = self.bearer(tokens)
        listed = client.get("/api/v1/sessions/")
        self.assertEqual(listed.status_code, 200)
        session = UserSession.objects.filter(user=self.user, status=UserSession.Status.ACTIVE).first()
        self.assertEqual(client.get(f"/api/v1/sessions/{session.pk}/").status_code, 200)
        self.assertEqual(client.get("/api/v1/sessions/status/").status_code, 200)
        revoked = client.post(f"/api/v1/sessions/{session.pk}/revoke/")
        self.assertEqual(revoked.status_code, 200, revoked.content)
        # The access token was bound to that session: it stops working immediately.
        self.assertEqual(client.get("/api/v1/auth/me/").status_code, 401)

    def test_logout_all_ends_every_session(self):
        first = self.real_login()
        cache.clear()
        second = self.real_login()
        response = self.bearer(first).post("/api/v1/auth/logout-all/")
        self.assertEqual(response.status_code, 200, response.content)
        self.assertFalse(UserSession.objects.filter(user=self.user, status=UserSession.Status.ACTIVE).exists())
        self.assertEqual(self.bearer(second).get("/api/v1/auth/me/").status_code, 401)

    def test_password_change_requires_current_password_and_revokes_sessions(self):
        tokens = self.real_login()
        client = self.bearer(tokens)
        wrong = client.post(
            "/api/v1/auth/password/change/",
            {"current_password": "not-the-password", "new_password": "a-new-safe-password-789"},
            format="json",
        )
        self.assertEqual(wrong.status_code, 400)
        changed = client.post(
            "/api/v1/auth/password/change/",
            {"current_password": PASSWORD, "new_password": "a-new-safe-password-789"},
            format="json",
        )
        self.assertEqual(changed.status_code, 200, changed.content)
        self.assertEqual(client.get("/api/v1/auth/me/").status_code, 401)
        cache.clear()
        self.assertEqual(login(APIClient(), self.user.email, "a-new-safe-password-789").status_code, 200)

    def test_profile_update_and_token_verify(self):
        tokens = self.real_login()
        client = self.bearer(tokens)
        updated = client.patch("/api/v1/auth/profile/", {"first_name": "Ada"}, format="json")
        self.assertEqual(updated.status_code, 200, updated.content)
        self.user.refresh_from_db()
        self.assertEqual(self.user.first_name, "Ada")
        verified = APIClient().post("/api/v1/auth/verify/", {"token": tokens["access"]}, format="json")
        self.assertEqual(verified.status_code, 200, verified.content)
        rejected = APIClient().post("/api/v1/auth/verify/", {"token": "not-a-jwt"}, format="json")
        self.assertEqual(rejected.status_code, 401)

    def test_jwks_publishes_only_public_material(self):
        get_active_signing_key()
        response = APIClient().get("/api/v1/auth/jwks/")
        self.assertEqual(response.status_code, 200)
        body = response.content.decode()
        self.assertIn('"kty"', body)
        for private_member in ('"d"', '"p"', '"q"', "PRIVATE KEY"):
            self.assertNotIn(private_member, body)


class PlatformMachineIdentityTests(IsolatedThrottleTestCase):
    def setUp(self):
        super().setUp()
        self.admin = make_verified_user("platform-ops@example.com")
        self.admin.is_superuser = True
        self.admin.save(update_fields=["is_superuser"])
        self.client = APIClient()
        self.client.force_authenticate(self.admin, {"amr": "mfa"})

    def test_signing_keys_are_listed_and_rotated_without_private_material(self):
        rotated = self.client.post("/api/v1/security/signing-keys/rotate/")
        self.assertEqual(rotated.status_code, 201, rotated.content)
        listed = self.client.get("/api/v1/security/signing-keys/")
        self.assertEqual(listed.status_code, 200)
        self.assertNotIn("PRIVATE KEY", listed.content.decode())
        key = SigningKey.objects.first()
        self.assertEqual(self.client.get(f"/api/v1/security/signing-keys/{key.pk}/").status_code, 200)

    def test_service_account_issues_tokens_and_introspects(self):
        created = self.client.post(
            "/api/v1/security/service-accounts/",
            {"name": "gateway", "scopes": ["auth.verify_token"]},
            format="json",
        )
        self.assertEqual(created.status_code, 201, created.content)
        data = created.json()["data"]
        listed = self.client.get("/api/v1/security/service-accounts/")
        self.assertEqual(listed.status_code, 200)
        self.assertNotIn(data["client_secret"], listed.content.decode())
        self.assertEqual(self.client.get(f"/api/v1/security/service-accounts/{data['id']}/").status_code, 200)

        bad = APIClient().post(
            "/api/v1/auth/client-credentials/",
            {"client_id": data["client_id"], "client_secret": "wrong-secret"},
            format="json",
        )
        self.assertEqual(bad.status_code, 401)
        issued = APIClient().post(
            "/api/v1/auth/client-credentials/",
            {"client_id": data["client_id"], "client_secret": data["client_secret"]},
            format="json",
        )
        self.assertEqual(issued.status_code, 200, issued.content)
        machine_token = issued.json()["data"]["access_token"]

        caller = APIClient()
        caller.credentials(HTTP_AUTHORIZATION=f"Bearer {machine_token}")
        introspected = caller.post("/api/v1/auth/introspect/", {"token": machine_token}, format="json")
        self.assertEqual(introspected.status_code, 200, introspected.content)
        self.assertTrue(introspected.json()["data"]["active"])

        removed = self.client.delete(f"/api/v1/security/service-accounts/{data['id']}/")
        self.assertIn(removed.status_code, (200, 204))
        self.assertFalse(ServiceAccount.objects.filter(pk=data["id"], status=ServiceAccount.Status.ACTIVE).exists())

    def test_tenant_admins_cannot_manage_platform_identities(self):
        owner = make_verified_user("not-platform@example.com")
        tenant, _ = create_owned_tenant(owner, "Not Platform Co")
        client = APIClient()
        client.force_authenticate(owner, {"tenant_id": str(tenant.pk), "amr": "mfa"})
        self.assertEqual(client.get("/api/v1/security/signing-keys/").status_code, 403)
        self.assertEqual(client.post("/api/v1/security/signing-keys/rotate/").status_code, 403)
        self.assertEqual(client.get("/api/v1/security/service-accounts/").status_code, 403)
