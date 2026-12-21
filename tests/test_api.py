"""API v1: acceso, contenido y fidelidad a su esquema."""

import json
from typing import Any
from urllib.parse import urlsplit

import pytest
from conftest import PASSWORD
from django.contrib.staticfiles import finders
from django.test import Client
from django.utils.translation import gettext
from drf_spectacular.drainage import GENERATOR_STATS
from drf_spectacular.validation import validate_schema
from jsonschema import Draft202012Validator, FormatChecker
from openapi import COPY, text

from accounts.models import User
from api.schema import openapi
from api.views import REDOC_STYLES
from audit.models import AuditEvent
from authorization import people
from authorization.catalog import SYSTEM_ROLES, Permission
from authorization.models import RoleAssignment
from authorization.services import system_role

PATHS = ["/api/v1/people/", "/api/v1/audit-events/"]


@pytest.fixture
def auditor(client: Client, person: User) -> Client:
    RoleAssignment.objects.create(user=person, role=system_role("platform.auditor"))
    client.force_login(person)
    return client


def conforms(path: str, response: Any) -> Any:
    """Comprueba la respuesta contra el esquema y la devuelve."""
    schema = openapi()
    documented = schema["paths"][path]["get"]["responses"][str(response.status_code)]
    body = json.loads(response.content)
    target = documented["content"]["application/json"]["schema"]
    root = {**target, "components": closed(schema["components"])}
    Draft202012Validator(root, format_checker=FormatChecker()).validate(body)
    return body


def closed(node: Any) -> Any:
    """El esquema sin admitir campos que no enumera."""
    if isinstance(node, list):
        return [closed(item) for item in node]
    if not isinstance(node, dict):
        return node
    extra = {"additionalProperties": False} if isinstance(node.get("properties"), dict) else {}
    return extra | {key: closed(value) for key, value in node.items()}


# Esquema


def test_schema_is_valid_and_matches_its_copy() -> None:
    openapi.cache_clear()
    GENERATOR_STATS.reset()
    schema = openapi()

    validate_schema(schema)  # type: ignore[no-untyped-call]
    assert not GENERATOR_STATS, "drf-spectacular no entiende alguna vista"
    assert schema["info"]["version"] == "1.0.0"
    assert all(path.startswith("/api/v1/") for path in schema["paths"])
    assert COPY.read_text(encoding="utf-8") == text(), "Ejecuta: uv run python tests/openapi.py"


def test_every_response_matches_the_schema(owner_client: Client, person: User) -> None:
    owner = User.objects.get(email="ana@x.org")
    people.assign_role(owner, person, "platform.auditor", None)
    event = AuditEvent.objects.order_by("-id")[0]

    me = conforms("/api/v1/me/", owner_client.get("/api/v1/me/"))
    assert me["email"] == "ana@x.org"
    assert set(me["permissions"]) == set(Permission)
    listed = conforms("/api/v1/people/", owner_client.get("/api/v1/people/"))
    assert [p["email"] for p in listed["results"]] == ["ana@x.org", "eva@x.org"]
    one = owner_client.get(f"/api/v1/people/{person.pk}/")
    roles = conforms("/api/v1/people/{person_id}/", one)["roles"]
    assert [r["code"] for r in roles] == ["platform.auditor"]
    events = conforms("/api/v1/audit-events/", owner_client.get("/api/v1/audit-events/"))
    assert len(events["results"]) == AuditEvent.objects.count()
    found = owner_client.get(f"/api/v1/audit-events/{event.pk}/")
    detail = conforms("/api/v1/audit-events/{event_id}/", found)
    assert (detail["action"], detail["target_id"]) == ("role.granted", "platform.auditor")

    # También los errores.
    missing = owner_client.get(f"/api/v1/people/{event.pk}/")
    assert conforms("/api/v1/people/{person_id}/", missing)["code"] == "not_found"
    bad = owner_client.get("/api/v1/audit-events/?actor_id=x")
    assert set(conforms("/api/v1/audit-events/", bad)["fields"]) == {"actor_id"}


# Acceso


def test_without_session(client: Client, owner: User) -> None:
    for path in PATHS:
        response = client.get(path)
        assert response.status_code == 401
        assert response["WWW-Authenticate"] == "Session"
        assert conforms(path, response)["code"] == "not_authenticated"


def test_role_decides_and_is_read_every_time(client: Client, person: User) -> None:
    client.force_login(person)
    assert client.get("/api/v1/me/").json()["permissions"] == []
    for path in PATHS:
        response = client.get(path)
        assert response.status_code == 403
        assert conforms(path, response)["code"] == "permission_denied"

    role = RoleAssignment.objects.create(user=person, role=system_role("platform.auditor"))
    assert [client.get(path).status_code for path in PATHS] == [200, 200]
    granted = client.get("/api/v1/me/").json()["permissions"]
    assert set(granted) == SYSTEM_ROLES["platform.auditor"].permissions
    role.delete()
    assert [client.get(path).status_code for path in PATHS] == [403, 403]


def test_suspension_closes_the_api(auditor: Client, person: User) -> None:
    owner = User.objects.get(email="ana@x.org")
    assert auditor.get(PATHS[0]).status_code == 200

    people.suspend(owner, person)

    assert auditor.get(PATHS[0]).status_code == 401
    assert auditor.get("/api/v1/me/").status_code == 401


def test_idle_session_must_be_confirmed(auditor: Client) -> None:
    session = auditor.session
    session["authenticated_at"] -= 31 * 60
    session.save()

    for path in PATHS:
        response = auditor.get(path)
        assert response.status_code == 403
        assert conforms(path, response)["code"] == "confirmation_required"
    assert auditor.get("/api/v1/me/").status_code == 200

    auditor.post("/console/", {"confirm_method": "GET", "confirm_password": PASSWORD})
    assert auditor.get(PATHS[0]).status_code == 200


@pytest.mark.parametrize("method", ["post", "put", "patch", "delete", "options"])
def test_nothing_can_be_changed(owner_client: Client, method: str) -> None:
    for path in ("/api/v1/me/", *PATHS):
        response = getattr(owner_client, method)(path)
        assert response.status_code == 405
        assert response.json()["code"] == "method_not_allowed"


def test_credentials_of_other_schemes_are_ignored(client: Client, owner: User) -> None:
    headers = {"authorization": "Basic YW5hQHgub3JnOngK"}
    assert client.get(PATHS[0], headers=headers).status_code == 401


# Contenido


def test_deleted_people_and_secrets_do_not_appear(auditor: Client, person: User) -> None:
    owner = User.objects.get(email="ana@x.org")
    gone, _, _ = people.create(owner, "luis@x.org", "Luis")
    people.delete(owner, gone)

    body = auditor.get("/api/v1/people/").content.decode()

    assert str(gone.pk) not in body
    assert "argon2" not in body
    assert "password" not in body
    assert auditor.get(f"/api/v1/people/{gone.pk}/").status_code == 404
    # Sus hechos sí, por identificador.
    found = auditor.get(f"/api/v1/audit-events/?subject_id={gone.pk}")
    assert {e["action"] for e in found.json()["results"]} >= {"user.created", "user.deleted"}
    assert "luis@x.org" not in found.content.decode()


@pytest.mark.parametrize("path", PATHS)
def test_pages_cover_everything_once(auditor: Client, path: str) -> None:
    owner = User.objects.get(email="ana@x.org")
    for number in range(5):
        people.create(owner, f"p{number}@x.org")
    total = len(auditor.get(path).json()["results"])
    seen: list[str] = []
    url: str | None = f"{path}?page_size=2"
    while url:
        page = conforms(path, auditor.get(url))
        seen += [row["id"] for row in page["results"]]
        url = page["next"]
        # Relativa: no repite el host de la petición.
        assert url is None or not urlsplit(url).netloc
    assert len(seen) == len(set(seen)) == total > 5


@pytest.mark.parametrize(
    ("query", "status", "field"),
    [
        ("since=ayer", 400, "since"),
        ("outcome=x", 400, "outcome"),
        ("actor=5e2b6b39-0a53-4b52-a7a5-0d4b0b1f0a01", 400, "actor"),
        ("action=%00", 400, "action"),
        ("since=0001-01-01T00:00:00%2B14:00", 400, "since"),
        ("cursor=x", 404, None),
        # «p=zzz», una posición que no es de esta lista.
        ("cursor=cD16eno%3D", 404, None),
    ],
)
def test_wrong_parameters_are_rejected(
    owner_client: Client, query: str, status: int, field: str | None
) -> None:
    response = owner_client.get(f"/api/v1/audit-events/?{query}")

    assert response.status_code == status
    body = conforms("/api/v1/audit-events/", response)
    assert list(body.get("fields", {})) == ([field] if field else [])


def test_messages_are_in_spanish(owner_client: Client) -> None:
    body = owner_client.get("/api/v1/audit-events/?actor_id=x").json()
    assert "UUID válido" in body["fields"]["actor_id"][0]
    # Sin cambiar los de los formularios, que DRF también traduce.
    assert gettext("This field is required.") == "Este campo es obligatorio."


# Documentación


def test_documentation_is_local_and_needs_a_role(client: Client, person: User) -> None:
    client.force_login(person)
    for path in ("/api/docs/", "/api/redoc/"):
        assert client.get(path).status_code == 404
    assert client.get("/api/v1/openapi.json").status_code == 403

    RoleAssignment.objects.create(user=person, role=system_role("platform.auditor"))
    assert client.get("/api/v1/openapi.json").json() == openapi()
    for path in ("/api/docs/", "/api/redoc/"):
        page = client.get(path).content.decode()
        assert "http" not in page
        for source in [part.split('"')[0] for part in page.split('src="')[1:]]:
            assert finders.find(source.removeprefix("/static/")), source


def test_only_redoc_relaxes_the_policy_and_with_a_nonce(owner_client: Client) -> None:
    base = owner_client.get("/api/docs/")["Content-Security-Policy"]
    first, second = (owner_client.get("/api/redoc/") for _ in range(2))

    assert "nonce" not in base
    policy = first["Content-Security-Policy"]
    nonce = policy.split("'nonce-")[1].split("'")[0]
    assert policy.replace(f" 'nonce-{nonce}' {REDOC_STYLES}", "") == base
    assert "unsafe" not in policy
    assert f'data-nonce="{nonce}"' in first.content.decode()
    assert nonce not in second["Content-Security-Policy"]


def test_browsable_api_is_not_published(client: Client, owner: User) -> None:
    assert client.get("/static/rest_framework/css/default.css").status_code == 404
