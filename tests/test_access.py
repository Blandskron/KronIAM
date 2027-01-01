import json
import subprocess
import sys
from datetime import timedelta
from typing import Any
from unittest.mock import patch

import pytest
from conftest import PASSWORD, get_static
from django.contrib.auth.hashers import Argon2PasswordHasher
from django.contrib.sessions.models import Session
from django.db import OperationalError
from django.test import Client
from running import environment

from accounts import services
from accounts.models import User
from audit.models import AuditEvent
from core.http import local_path
from core.limits import Limit

SESSION = "kroniam_session"


def log_in(client: Client, email: str = "ana@x.org", password: str = PASSWORD, **extra: str) -> Any:
    return client.post("/login/", {"email": email, "password": password, **extra})


def test_login_changes_the_session_and_logout_deletes_it(client: Client, owner: User) -> None:
    session = client.session
    session["antes"] = "1"
    session.save()
    before = session.session_key

    assert log_in(client, " Ana@X.org ").status_code == 302

    after = client.cookies[SESSION].value
    assert after != before
    assert not Session.objects.filter(pk=before).exists()
    assert client.get("/console/").status_code == 200

    # Salir exige POST y borra la sesión también en el servidor.
    assert client.get("/logout/").status_code == 405
    assert client.get("/console/").status_code == 200
    client.post("/logout/")
    assert not Session.objects.filter(pk=after).exists()
    client.cookies[SESSION] = after
    assert client.get("/console/").status_code == 302

    events = AuditEvent.objects.filter(action__startswith="session.").order_by("pk")
    assert [(e.action, e.outcome, e.actor_id) for e in events] == [
        ("session.started", "success", owner.pk),
        ("session.ended", "success", owner.pk),
    ]


@pytest.mark.parametrize("kind", ["missing", "active", "suspended", "invited"])
def test_rejections_are_equal_in_text_and_cost(client: Client, owner: User, kind: str) -> None:
    if kind != "missing":
        password = None if kind == "invited" else PASSWORD
        User.objects.create_user("eva@x.org", password, status=kind)
    calls: list[str] = []
    encode, verify = Argon2PasswordHasher.encode, Argon2PasswordHasher.verify

    def spy_encode(*args: Any, **kwargs: Any) -> str:
        calls.append("encode")
        return encode(*args, **kwargs)

    def spy_verify(*args: Any, **kwargs: Any) -> bool:
        calls.append("verify")
        return verify(*args, **kwargs)

    sent = "equivocada" if kind == "active" else PASSWORD
    with (
        patch.object(Argon2PasswordHasher, "encode", spy_encode),
        patch.object(Argon2PasswordHasher, "verify", spy_verify),
    ):
        response = log_in(client, "eva@x.org", sent)

    assert len(calls) == 1, calls
    assert response.status_code == 200
    assert "El correo o la contraseña no son correctos." in response.content.decode()
    assert sent not in response.content.decode()
    assert SESSION not in response.cookies
    event = AuditEvent.objects.get(action="session.started")
    assert (event.outcome, event.actor_type, event.metadata) == ("failure", "anonymous", {})
    assert (event.subject_id is None) == (kind == "missing")


def test_suspending_closes_access_at_once(owner_client: Client) -> None:
    User.objects.update(status=User.Status.SUSPENDED)

    assert owner_client.get("/console/").status_code == 302


@pytest.mark.parametrize(
    "target",
    ["https://malo.example/", "//malo.example", "/\\malo.example", "javascript:alert(1)", "x", ""],
)
def test_external_next_is_ignored(client: Client, owner: User, target: str) -> None:
    assert local_path(target, "/") == "/"
    assert log_in(client, next=target)["Location"] == "/"
    # Con la sesión ya abierta, tampoco.
    assert client.get("/login/", {"next": target})["Location"] == "/"


def test_local_next_is_followed(client: Client, owner: User) -> None:
    assert client.get("/console/system/")["Location"] == "/login/?next=/console/system/"
    assert log_in(client, next="/console/system/")["Location"] == "/console/system/"


@pytest.mark.parametrize("path", ["/login/", "/logout/", "/theme/", "/recover/x/"])
def test_forms_require_a_csrf_token(owner: User, path: str) -> None:
    response = Client(enforce_csrf_checks=True).post(path)

    assert response.status_code == 403
    assert "La página ha caducado" in response.content.decode()


def test_account_limit(client: Client, owner: User) -> None:
    for _ in range(9):
        log_in(client, "ana@x.org", "equivocada")
    # Acertar limpia la cuenta.
    assert log_in(client).status_code == 302
    client.post("/logout/")
    for email in ("ana@x.org", "nadie@x.org"):
        for _ in range(10):
            assert log_in(client, email, "equivocada").status_code == 200

        response = log_in(client, email)

        assert response.status_code == 429
        assert 0 < int(response["Retry-After"]) <= 900


def test_client_limit_covers_every_account(owner: User) -> None:
    def attempt(address: str, email: str) -> int:
        return log_in(Client(REMOTE_ADDR=address), email).status_code  # type: ignore[no-any-return]

    with patch.object(services, "CLIENT_LIMIT", Limit("prueba", 2, timedelta(minutes=1))):
        # Un abonado IPv6 dispone de toda su red /64.
        statuses = [attempt(f"2001:db8::{n}", f"u{n}@x.org") for n in range(1, 4)]
        assert statuses == [200, 200, 429]
        assert attempt("2001:db8:0:1::1", "u4@x.org") == 200


def test_headers_and_cookies(client: Client, owner: User) -> None:
    cookie = log_in(client).cookies[SESSION]
    page = client.get("/console/")

    assert cookie["httponly"]
    assert cookie["samesite"] == "Lax"
    assert cookie["max-age"] == 14 * 24 * 3600
    policy = page["Content-Security-Policy"]
    assert "default-src 'none'" in policy
    assert "frame-ancestors 'none'" in policy
    assert "unsafe" not in policy
    assert page["X-Frame-Options"] == "DENY"
    assert page["X-Content-Type-Options"] == "nosniff"
    assert "camera=()" in page["Permissions-Policy"]
    assert page["Cache-Control"] == "no-store"
    static = get_static(client, "/static/kds/core.css")
    assert static.status_code == 200
    assert "no-store" not in static["Cache-Control"]


@pytest.mark.parametrize(
    ("url", "prefix", "secure", "years"),
    [
        ("https://id.example.org", "__Host-", True, 1),
        ("http://localhost:8080", "", False, 0),
        # El navegador lo guarda por nombre: dejaría sin abrir los demás puertos de localhost.
        ("https://localhost:8443", "__Host-", True, 0),
    ],
)
def test_https_protects_every_cookie_and_stays(
    url: str, prefix: str, secure: bool, years: int
) -> None:
    code = """
import json
from config import settings as s
print(json.dumps({
    s.SESSION_COOKIE_NAME: s.SESSION_COOKIE_SECURE,
    s.CSRF_COOKIE_NAME: s.CSRF_COOKIE_SECURE,
    s.THEME_COOKIE_NAME: s.SESSION_COOKIE_SECURE,
    "hsts": s.SECURE_HSTS_SECONDS,
}))
"""
    result = subprocess.run(
        [sys.executable, "-c", code],
        env=environment(KRONIAM_PUBLIC_URL=url),
        capture_output=True,
        check=True,
        timeout=60,
    )

    assert json.loads(result.stdout) == {
        f"{prefix}kroniam_session": secure,
        f"{prefix}kroniam_csrf": secure,
        f"{prefix}kroniam_theme": secure,
        "hsts": years * 365 * 24 * 3600,
    }


def test_inactivity_ends_the_session(client: Client, owner: User) -> None:
    log_in(client)
    Session.objects.update(expire_date="2100-01-01T00:00:00Z")
    client.get("/console/")
    assert Session.objects.get().expire_date.year < 2100

    Session.objects.update(expire_date="2000-01-01T00:00:00Z")
    assert client.get("/console/").status_code == 302


def test_theme_is_remembered(client: Client, owner: User) -> None:
    def page() -> str:
        return client.get("/login/").content.decode()

    follows_the_system = 'theme.js" data-theme=""></script>'
    assert follows_the_system in page()
    assert client.post("/theme/", {"theme": "dark", "next": "/login/"})["Location"] == "/login/"
    # Sobrevive a cerrar el navegador y, como no es de la sesión, a salir.
    assert client.cookies["kroniam_theme"]["max-age"] > 30 * 24 * 3600
    log_in(client)
    client.post("/logout/")
    assert 'data-density="default" data-theme="dark">' in page()
    assert 'theme.js" data-theme="dark"></script>' in page()

    assert client.post("/theme/", {"theme": "", "next": "https://malo.example"})["Location"] == "/"
    assert follows_the_system in page()
    client.cookies["kroniam_theme"] = "<script>"
    assert 'data-theme="light"' in page()


def test_database_failure_is_503(client: Client, owner: User) -> None:
    client.get("/login/")
    with patch("accounts.services.limits.attempt", side_effect=OperationalError("db.interna")):
        response = log_in(client)

    assert response.status_code == 503
    assert "db.interna" not in response.content.decode()
