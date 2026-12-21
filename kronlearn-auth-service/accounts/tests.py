"""Tests de seguridad, healthcheck y flujo auth para KRONLEARN-AUTH-SERVICE."""

from io import StringIO
from unittest.mock import patch

import jwt
from cryptography.hazmat.primitives import serialization
from cryptography.hazmat.primitives.asymmetric import rsa
from django.contrib.auth.models import Group, User
from django.core.management import call_command
from django.test import TestCase, override_settings
from rest_framework.test import APIClient


def _ephemeral_rsa():
    priv = rsa.generate_private_key(public_exponent=65537, key_size=2048)
    return (
        priv.private_bytes(
            encoding=serialization.Encoding.PEM,
            format=serialization.PrivateFormat.PKCS8,
            encryption_algorithm=serialization.NoEncryption(),
        ),
        priv.public_key().public_bytes(
            encoding=serialization.Encoding.PEM,
            format=serialization.PublicFormat.SubjectPublicKeyInfo,
        ),
    )


_TEST_PRIV, _TEST_PUB = _ephemeral_rsa()


def _test_rsa_pair():
    return _TEST_PRIV, _TEST_PUB


class AuthServiceTests(TestCase):
    def setUp(self):
        self.client = APIClient()

    def test_health_endpoint(self):
        resp = self.client.get("/health")
        self.assertEqual(resp.status_code, 200)
        self.assertEqual(resp.json()["status"], "ok")

    def test_no_hardcoded_superuser_created(self):
        self.assertFalse(User.objects.filter(username="kronlearn").exists())

    def test_register_login_and_me_flow(self):
        priv, pub = _test_rsa_pair()
        with override_settings(
            SIMPLE_JWT={
                "ALGORITHM": "RS256",
                "SIGNING_KEY": priv,
                "VERIFYING_KEY": pub,
                "ROTATE_REFRESH_TOKENS": True,
                "BLACKLIST_AFTER_ROTATION": True,
                "AUTH_COOKIE_SECURE": False,
            }
        ):
            with patch("accounts.views.register_view.requests.post") as mock_post:
                mock_post.return_value.status_code = 200
                r_reg = self.client.post(
                    "/auth/register/",
                    {"username": "ada", "email": "ada@kronlearn.ai", "password": "StrongPassword123!"},
                    format="json",
                )
            self.assertEqual(r_reg.status_code, 201)

            r_login = self.client.post(
                "/auth/login/",
                {"username": "ada", "password": "StrongPassword123!"},
                format="json",
            )
            self.assertEqual(r_login.status_code, 200)
            access = r_login.json()["access_token"]

            self.client.credentials(HTTP_AUTHORIZATION=f"Bearer {access}")
            r_me = self.client.get("/auth/me/")
            self.assertEqual(r_me.status_code, 200)
            self.assertEqual(r_me.json()["username"], "ada")

            r_export = self.client.get("/auth/me/export/")
            self.assertEqual(r_export.status_code, 200)
            self.assertEqual(r_export.json()["username"], "ada")
            self.assertEqual(r_export.json()["email"], "ada@kronlearn.ai")

            r_erase = self.client.delete("/auth/me/")
            self.assertEqual(r_erase.status_code, 200)
            self.assertEqual(r_erase.json()["status"], "erased")

            user = User.objects.get(id=r_export.json()["id"])
            self.assertFalse(user.is_active)
            self.assertEqual(user.email, "")
            self.assertTrue(user.username.startswith("deleted_"))

    def test_jwt_claims_refresh_rotation_and_cookie_consistency(self):
        priv, pub = _test_rsa_pair()
        with override_settings(
            DEBUG=False,
            SIMPLE_JWT={
                "ALGORITHM": "RS256",
                "SIGNING_KEY": priv,
                "VERIFYING_KEY": pub,
                "ROTATE_REFRESH_TOKENS": True,
                "BLACKLIST_AFTER_ROTATION": True,
                "AUTH_COOKIE": "access_token",
                "AUTH_COOKIE_REFRESH": "kl_refresh",
                "AUTH_COOKIE_SECURE": False,
                "AUTH_COOKIE_HTTP_ONLY": True,
                "AUTH_COOKIE_SAMESITE": "Strict",
            },
        ):
            user = User.objects.create_user(
                username="admin_ada",
                email="admin_ada@kronlearn.ai",
                password="StrongPassword123!",
            )
            admin_group, _ = Group.objects.get_or_create(name="admin")
            user_group, _ = Group.objects.get_or_create(name="user")
            user.groups.add(admin_group, user_group)

            r_login = self.client.post(
                "/auth/login/",
                {"username": "admin_ada", "password": "StrongPassword123!"},
                format="json",
            )
            self.assertEqual(r_login.status_code, 200)
            payload = r_login.json()
            access_claims = jwt.decode(payload["access_token"], pub, algorithms=["RS256"])
            self.assertEqual(access_claims["sub"], str(user.id))
            self.assertEqual(access_claims["user_id"], user.id)
            self.assertEqual(access_claims["username"], "admin_ada")
            self.assertEqual(access_claims["email"], "admin_ada@kronlearn.ai")
            self.assertEqual(access_claims["groups"], ["admin", "user"])
            self.assertEqual(access_claims["token_type"], "access")
            self.assertEqual(access_claims["iss"], "kronlearn-auth-service")

            # Cookie refresh consistente con SIMPLE_JWT
            refresh_cookie = r_login.cookies["kl_refresh"]
            self.assertEqual(refresh_cookie["samesite"], "Strict")
            self.assertFalse(refresh_cookie["secure"])
            self.assertTrue(refresh_cookie["httponly"])
            self.assertGreater(int(refresh_cookie["max-age"]), 0)
            self.assertEqual(refresh_cookie["path"], "/")
            # La cookie heredada "refresh_token" (ruta "/") se expira para que no compita con la nueva
            self.assertEqual(r_login.cookies["refresh_token"].value, "")
            self.assertEqual(r_login.cookies["refresh_token"]["path"], "/")
            self.assertNotIn("access_token", r_login.cookies)
            # El refresh token nunca viaja en el cuerpo: un XSS no puede leerlo
            self.assertNotIn("refresh_token", payload)
            self.assertNotIn("refresh", payload)

            # Refresh lee la cookie (el cliente de pruebas la reenvía), rota el token y no lo expone
            old_refresh = refresh_cookie.value
            r_refresh = self.client.post("/auth/refresh/", {}, format="json")
            self.assertEqual(r_refresh.status_code, 200)
            ref_body = r_refresh.json()
            self.assertEqual(set(ref_body), {"access", "access_token"})
            self.assertNotEqual(r_refresh.cookies["kl_refresh"].value, old_refresh)
            ref_claims = jwt.decode(ref_body["access"], pub, algorithms=["RS256"])
            self.assertEqual(ref_claims["groups"], ["admin", "user"])
            self.assertEqual(ref_claims["token_type"], "access")
            self.assertEqual(r_refresh.cookies["kl_refresh"]["samesite"], "Strict")
            self.assertFalse(r_refresh.cookies["kl_refresh"]["secure"])

            # Un refresh enviado en el cuerpo se ignora: sin cookie no hay sesión
            fresh_cookie = self.client.cookies["kl_refresh"].value
            del self.client.cookies["kl_refresh"]
            r_body = self.client.post("/auth/refresh/", {"refresh": fresh_cookie}, format="json")
            self.assertEqual(r_body.status_code, 401)
            self.assertEqual(r_body.json()["code"], "refresh_missing")

            # Reutilizar el refresh token ya rotado debe fallar (blacklisted) y borrar la cookie
            self.client.cookies["kl_refresh"] = old_refresh
            r_replay = self.client.post("/auth/refresh/", {}, format="json")
            self.assertEqual(r_replay.status_code, 401)
            self.assertEqual(r_replay.cookies["kl_refresh"].value, "")

            # Cuerpo que no es objeto JSON: nunca 500
            self.client.cookies["kl_refresh"] = fresh_cookie
            r_bad = self.client.post("/auth/refresh/", ["not", "a", "dict"], format="json")
            self.assertEqual(r_bad.status_code, 200)

    def test_logout_blocks_cross_user_idor_and_allows_expired_access_logout(self):
        priv, pub = _test_rsa_pair()
        with override_settings(
            SIMPLE_JWT={
                "ALGORITHM": "RS256",
                "SIGNING_KEY": priv,
                "VERIFYING_KEY": pub,
                "ROTATE_REFRESH_TOKENS": True,
                "BLACKLIST_AFTER_ROTATION": True,
                "AUTH_COOKIE_SECURE": False,
                "AUTH_COOKIE_SAMESITE": "Lax",
            }
        ):
            User.objects.create_user(username="alice", email="alice@kronlearn.ai", password="StrongPassword123!")
            User.objects.create_user(username="bob", email="bob@kronlearn.ai", password="StrongPassword123!")

            r_alice = self.client.post(
                "/auth/login/", {"username": "alice", "password": "StrongPassword123!"}, format="json"
            )
            r_bob = self.client.post(
                "/auth/login/", {"username": "bob", "password": "StrongPassword123!"}, format="json"
            )
            bob_refresh = r_bob.cookies["kl_refresh"].value

            # Alice NO puede revocar el refresh token de Bob (IDOR), aunque llegue en su cookie
            self.client.credentials(HTTP_AUTHORIZATION=f"Bearer {r_alice.json()['access_token']}")
            self.client.cookies["kl_refresh"] = bob_refresh
            r_idor = self.client.post("/auth/logout/", {}, format="json")
            self.assertEqual(r_idor.status_code, 403)

            # Sin cookie no hay nada que revocar
            self.client.credentials()
            del self.client.cookies["kl_refresh"]
            self.assertEqual(self.client.post("/auth/logout/", {"refresh": bob_refresh}, format="json").status_code, 401)

            # Bob puede cerrar sesión incluso sin Authorization (ej. access expirado) y la cookie se borra
            self.client.cookies["kl_refresh"] = bob_refresh
            r_logout = self.client.post("/auth/logout/", {}, format="json")
            self.assertEqual(r_logout.status_code, 200)
            self.assertEqual(r_logout.cookies["kl_refresh"].value, "")

            # El refresh token de Bob quedó en blacklist
            self.client.cookies["kl_refresh"] = bob_refresh
            r_after = self.client.post("/auth/refresh/", {}, format="json")
            self.assertEqual(r_after.status_code, 401)

    def test_ensure_superuser_does_not_create_default_or_leak_password(self):
        out = StringIO()
        with patch.dict("os.environ", {}, clear=True):
            call_command("ensure_superuser", stdout=out)
        self.assertFalse(User.objects.filter(username="admin_kron").exists())
        self.assertNotIn("Password generado", out.getvalue())

        out_explicit = StringIO()
        with patch.dict(
            "os.environ",
            {
                "DJANGO_SUPERUSER_USERNAME": "ops_admin",
                "DJANGO_SUPERUSER_EMAIL": "ops@kronlearn.ai",
                "DJANGO_SUPERUSER_PASSWORD": "SuperSecretPassword123!",
            },
            clear=True,
        ):
            call_command("ensure_superuser", stdout=out_explicit)
        admin_user = User.objects.get(username="ops_admin")
        self.assertTrue(admin_user.is_superuser)
        self.assertTrue(admin_user.groups.filter(name="admin").exists())
        self.assertNotIn("SuperSecretPassword123!", out_explicit.getvalue())

    def test_ready_endpoint_and_health_method_restriction(self):
        self.assertEqual(self.client.post("/health").status_code, 405)

        with override_settings(SIMPLE_JWT={"SIGNING_KEY": b"", "VERIFYING_KEY": b""}):
            r_degraded = self.client.get("/ready")
            self.assertEqual(r_degraded.status_code, 503)
            self.assertEqual(r_degraded.json()["checks"]["jwt_keys"], "missing")

        priv, pub = _test_rsa_pair()
        with override_settings(SIMPLE_JWT={"SIGNING_KEY": priv, "VERIFYING_KEY": pub}):
            r_ready = self.client.get("/ready")
            self.assertEqual(r_ready.status_code, 200)
            self.assertEqual(r_ready.json()["status"], "ready")

    def test_register_rejects_non_string_types_without_500_and_erase_clears_privileges(self):
        r_bad = self.client.post(
            "/auth/register/",
            {"username": ["bad"], "email": "x@kronlearn.ai", "password": "StrongPassword123!"},
            format="json",
        )
        self.assertEqual(r_bad.status_code, 400)

        priv, pub = _test_rsa_pair()
        with override_settings(
            SIMPLE_JWT={
                "ALGORITHM": "RS256",
                "SIGNING_KEY": priv,
                "VERIFYING_KEY": pub,
                "ROTATE_REFRESH_TOKENS": True,
                "BLACKLIST_AFTER_ROTATION": True,
                "AUTH_COOKIE_SECURE": False,
                "AUTH_COOKIE_SAMESITE": "Lax",
            }
        ):
            user = User.objects.create_superuser(
                username="erase_admin",
                email="erase_admin@kronlearn.ai",
                password="StrongPassword123!",
            )
            admin_group, _ = Group.objects.get_or_create(name="admin")
            user.groups.add(admin_group)

            r_login = self.client.post(
                "/auth/login/",
                {"username": "erase_admin", "password": "StrongPassword123!"},
                format="json",
            )
            self.assertEqual(r_login.status_code, 200)
            access = r_login.json()["access_token"]
            refresh = r_login.cookies["kl_refresh"].value

            self.client.credentials(HTTP_AUTHORIZATION=f"Bearer {access}")
            r_erase = self.client.delete("/auth/me/")
            self.assertEqual(r_erase.status_code, 200)

            user.refresh_from_db()
            self.assertFalse(user.is_active)
            self.assertFalse(user.is_staff)
            self.assertFalse(user.is_superuser)
            self.assertEqual(user.groups.count(), 0)
            self.assertTrue(user.username.startswith(f"deleted_{user.id}_"))

            # Refresh token del usuario borrado debe quedar rechazado
            self.client.credentials()
            self.client.cookies["kl_refresh"] = refresh
            r_ref = self.client.post("/auth/refresh/", {}, format="json")
            self.assertEqual(r_ref.status_code, 401)

    def test_account_lifecycle_profile_patch_password_change_and_reset_flow(self):
        from django.contrib.auth.tokens import default_token_generator
        from django.utils.encoding import force_bytes
        from django.utils.http import urlsafe_base64_encode

        priv, pub = _test_rsa_pair()
        with override_settings(
            SIMPLE_JWT={
                "ALGORITHM": "RS256",
                "SIGNING_KEY": priv,
                "VERIFYING_KEY": pub,
                "ROTATE_REFRESH_TOKENS": True,
                "BLACKLIST_AFTER_ROTATION": True,
                "AUTH_COOKIE_SECURE": False,
                "AUTH_COOKIE_SAMESITE": "Lax",
            }
        ):
            user = User.objects.create_user(
                username="lifecycle_user",
                email="life@kronlearn.ai",
                password="InitialPassword123!",
            )
            r_login = self.client.post(
                "/auth/login/",
                {"username": "lifecycle_user", "password": "InitialPassword123!"},
                format="json",
            )
            self.assertEqual(r_login.status_code, 200)
            old_refresh = r_login.cookies["kl_refresh"].value
            self.client.credentials(HTTP_AUTHORIZATION=f"Bearer {r_login.json()['access_token']}")

            # 1. PATCH /auth/me/ actualiza perfil y exporta campos completos
            r_patch = self.client.patch(
                "/auth/me/",
                {"first_name": "Ada", "last_name": "Lovelace", "email": "ada.life@kronlearn.ai"},
                format="json",
            )
            self.assertEqual(r_patch.status_code, 200)
            self.assertEqual(r_patch.json()["email"], "ada.life@kronlearn.ai")

            r_export = self.client.get("/auth/me/export/")
            self.assertEqual(r_export.status_code, 200)
            self.assertEqual(r_export.json()["first_name"], "Ada")
            self.assertEqual(r_export.json()["last_name"], "Lovelace")

            # 2. POST /auth/password/change/ cambia contraseña y revoca sesiones previas
            r_bad_pw = self.client.post(
                "/auth/password/change/",
                {"current_password": "WrongPassword!", "new_password": "NewStrongPassword456!"},
                format="json",
            )
            self.assertEqual(r_bad_pw.status_code, 400)

            r_change = self.client.post(
                "/auth/password/change/",
                {"current_password": "InitialPassword123!", "new_password": "NewStrongPassword456!"},
                format="json",
            )
            self.assertEqual(r_change.status_code, 200)
            self.assertIn("access_token", r_change.json())
            self.assertNotIn("refresh_token", r_change.json())
            self.assertNotEqual(r_change.cookies["kl_refresh"].value, old_refresh)

            self.client.credentials()
            self.client.cookies["kl_refresh"] = old_refresh
            self.assertEqual(self.client.post("/auth/refresh/", {}, format="json").status_code, 401)

            # 3. POST /auth/password/reset/ responde 200 genérico (anti-enumeración)
            with patch("accounts.views.password_view.requests.post") as mock_post:
                mock_post.return_value.status_code = 200
                r_req_unknown = self.client.post(
                    "/auth/password/reset/",
                    {"email": "noexiste@kronlearn.ai"},
                    format="json",
                )
                r_req_known = self.client.post(
                    "/auth/password/reset/",
                    {"email": "ada.life@kronlearn.ai"},
                    format="json",
                )
            self.assertEqual(r_req_unknown.status_code, 200)
            self.assertEqual(r_req_known.status_code, 200)
            self.assertEqual(r_req_unknown.json()["detail"], r_req_known.json()["detail"])

            # 4. POST /auth/password/reset/confirm/ restablece contraseña y rechaza reutilización
            user.refresh_from_db()
            uid = urlsafe_base64_encode(force_bytes(user.pk))
            reset_token = default_token_generator.make_token(user)

            r_confirm = self.client.post(
                "/auth/password/reset/confirm/",
                {"uid": uid, "token": reset_token, "new_password": "ResetStrongPassword789!"},
                format="json",
            )
            self.assertEqual(r_confirm.status_code, 200)

            # Reutilizar el mismo token de reset debe fallar
            r_replay = self.client.post(
                "/auth/password/reset/confirm/",
                {"uid": uid, "token": reset_token, "new_password": "AnotherStrongPassword000!"},
                format="json",
            )
            self.assertEqual(r_replay.status_code, 400)

            # Login con la nueva contraseña funciona
            r_new_login = self.client.post(
                "/auth/login/",
                {"username": "lifecycle_user", "password": "ResetStrongPassword789!"},
                format="json",
            )
            self.assertEqual(r_new_login.status_code, 200)
