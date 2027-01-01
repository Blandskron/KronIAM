from dataclasses import replace
from pathlib import Path
from typing import Any
from unittest.mock import patch
from uuid import uuid4

import pytest
from conftest import PASSWORD, get_static
from django.db import OperationalError
from django.test import Client
from django.utils import timezone
from pytest_django import Settings

from accounts.models import User
from audit.models import AuditEvent
from core import instance
from core.config import Profile
from installation.services import invitation, issue_code, public_url

pytestmark = [pytest.mark.django_db, pytest.mark.usefixtures("volume")]


def answers(**changes: str) -> dict[str, str]:
    data = {
        "name": "Ana",
        "email": "ana@x.org",
        "password": PASSWORD,
        "password_again": PASSWORD,
        "public_url": "http://localhost:8080/",
        "confirm_url": "on",
    }
    return data | changes


@pytest.mark.parametrize(
    "path", ["/login/", "/console/", "/console/system/", "/django-admin/", "/recover/x/", "/nada"]
)
def test_only_setup_answers_before_initializing(client: Client, path: str) -> None:
    assert client.get(path).status_code == 503
    front = client.get("/").content.decode()
    assert 'href="/setup/"' in front
    assert "kroniam create-owner --email" in front
    # Lo que aún no responde no se ofrece.
    assert "/api/" not in front
    assert client.get("/setup/").status_code == 200
    assert get_static(client, "/static/kds/core.css").status_code == 200
    assert client.get("/health/live").status_code == 200
    # Un programa lo entiende sin leer una página.
    assert client.get("/api/v1/me/").json()["code"] == "unavailable"


def test_setup_creates_the_owner_and_logs_in(client: Client) -> None:
    code, _ = issue_code()

    response = client.post("/setup/", answers(code=code))

    assert response["Location"] == "/console/"
    assert client.get("/console/").status_code == 200
    assert public_url() == "http://localhost:8080"
    assert AuditEvent.objects.filter(action="session.started").count() == 1
    for method in (client.get, client.post, Client().get, Client().post):
        assert method("/setup/").status_code == 404
    assert User.objects.count() == 1


def test_the_link_of_the_log_saves_typing_the_code(client: Client) -> None:
    link = invitation()
    assert link
    assert link.startswith("http://localhost:8080/setup/?code=")
    path = link.removeprefix("http://localhost:8080")
    code = path.partition("=")[2]
    page = client.get(path).content.decode()
    assert f'value="{code}"' in page
    assert "Consigue el código" not in page

    # Un error en otro campo no obliga a buscarlo otra vez.
    page = client.post(path, answers(code=code, email="no es")).content.decode()
    assert f'value="{code}"' in page
    assert client.post(path, answers(code=code))["Location"] == "/console/"
    assert invitation() is None


def test_a_spent_link_explains_how_to_get_another(client: Client) -> None:
    link = invitation()
    assert link
    issue_code()
    code = link.partition("=")[2]
    page = client.post(f"/setup/?code={code}", answers(code=code)).content.decode()
    assert "no es válido o ha caducado" in page
    assert "Consigue el código" in page


@pytest.mark.parametrize(
    "changes",
    [
        {"public_url": "https://id.example.org"},
        {"profile": Profile.PRODUCTION, "public_url": "https://id.example.org"},
        {"setup_code": "un-codigo-montado-largo"},
    ],
)
def test_no_code_reaches_the_log_of_a_real_deployment(
    settings: Settings, changes: dict[str, Any]
) -> None:
    settings.KRONIAM = replace(settings.KRONIAM, **changes)
    with patch("installation.services.issue_code", side_effect=AssertionError):
        assert invitation() is None


def test_errors_keep_what_was_typed_except_secrets(client: Client) -> None:
    issue_code()

    html = client.post("/setup/", answers(code="CODIGO-ERRONEO")).content.decode()

    assert "El código no es válido o ha caducado." in html
    for kept in ("Ana", "ana@x.org", "http://localhost:8080"):
        assert f'value="{kept}' in html
    assert "CODIGO-ERRONEO" not in html
    assert PASSWORD not in html
    assert not User.objects.exists()


@pytest.mark.parametrize(
    ("changes", "message"),
    [
        ({"password": "corta", "password_again": "corta"}, "15"),
        ({"password_again": "otra"}, "no coinciden"),
        ({"email": "no es"}, "correo"),
        ({"confirm_url": ""}, "Confirma la dirección"),
        ({"public_url": "http://localhost:8080/ruta"}, "solo el esquema"),
        ({"public_url": "nada"}, "solo el esquema"),
        ({"public_url": "http://id.example.org"}, "solo el esquema"),
        ({"public_url": "https://id.example.org"}, "KRONIAM_PUBLIC_URL"),
        ({"public_url": "https://localhost"}, "KRONIAM_PUBLIC_URL"),
    ],
)
def test_invalid_answers_do_not_spend_the_code(
    client: Client, changes: dict[str, str], message: str
) -> None:
    code, _ = issue_code()

    response = client.post("/setup/", answers(code=code, **changes))

    assert "app-error" in response.content.decode()
    assert message in response.content.decode()
    assert not User.objects.exists()
    client.post("/setup/", answers(code=code))
    assert User.objects.count() == 1


def test_deployment_url_cannot_be_changed(client: Client, settings: Settings) -> None:
    settings.KRONIAM = replace(settings.KRONIAM, public_url="https://id.example.org")
    code, _ = issue_code()

    # Con la dirección fijada no se pregunta ni se pide confirmarla.
    assert "Dirección de KronIAM" not in client.get("/setup/").content.decode()
    form = answers(code=code, public_url="http://localhost:1")
    del form["confirm_url"]
    client.post("/setup/", form)

    assert User.objects.exists()
    assert public_url() == "https://id.example.org"


def test_too_many_codes(client: Client) -> None:
    issue_code()
    for _ in range(10):
        assert client.post("/setup/", answers(code="mal")).status_code == 200

    response = client.post("/setup/", answers(code="mal"))

    assert response.status_code == 429
    assert int(response["Retry-After"]) > 0


def test_blocked_installation_has_no_setup(client: Client, settings: Settings) -> None:
    instance.mark_initialized(settings.KRONIAM, uuid4(), timezone.now())

    for path in ("/", "/setup/", "/login/"):
        response = client.get(path)
        assert response.status_code == 503
        assert "bloqueada" in response.content.decode()


def test_failures_are_not_taken_for_a_new_installation(client: Client, volume: Path) -> None:
    with patch("installation.middleware.status", side_effect=OperationalError):
        assert client.get("/setup/").status_code == 503
    (volume / "instance.json").write_text("{}", encoding="ascii")
    assert client.get("/setup/").status_code == 503


def test_setup_requires_a_csrf_token() -> None:
    assert Client(enforce_csrf_checks=True).post("/setup/").status_code == 403
