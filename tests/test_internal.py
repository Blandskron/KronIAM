"""Dirección interna para otros contenedores (ADR-16)."""

from collections.abc import Iterator
from dataclasses import replace

import pytest
from django.test import Client as Http
from oauth2_provider.settings import oauth2_settings
from pytest_django import Settings
from relying import ISSUER, App, claims_of

from accounts.models import User
from organizations.models import Membership, Organization

pytestmark = pytest.mark.django_db
INTERNAL = "http://kroniam:8000"
API = "https://api.notas.example.org"


@pytest.fixture(autouse=True)
def addresses(owner: User, settings: Settings) -> Iterator[None]:
    settings.KRONIAM = replace(
        settings.KRONIAM, public_url=ISSUER, internal_url=INTERNAL, internal_host="kroniam"
    )
    settings.ALLOWED_HOSTS = ["testserver", "id.example.org", "kroniam"]
    oauth2_settings.reload()
    yield
    oauth2_settings.reload()


@pytest.fixture
def app(owner: User, person: User) -> App:
    organization = Organization.objects.get(is_default=True)
    Membership.objects.create(user=person, organization=organization, status="active")
    return App.create(owner, person, resource=API)


def inside() -> Http:
    return Http(HTTP_HOST="kroniam:8000")


def test_discovery_inside_points_inside_except_for_the_browser() -> None:
    data = inside().get("/.well-known/openid-configuration").json()
    assert data["issuer"] == ISSUER
    assert data["authorization_endpoint"] == f"{ISSUER}/oauth/authorize"
    assert data["end_session_endpoint"] == f"{ISSUER}/oauth/logout"
    for name in ("token", "userinfo", "revocation", "introspection"):
        assert data[f"{name}_endpoint"].startswith(f"{INTERNAL}/oauth/")
    assert data["jwks_uri"] == f"{INTERNAL}/oauth/jwks.json"
    # Por la pública, nada cambia.
    outside = Http(HTTP_HOST="id.example.org").get("/.well-known/openid-configuration").json()
    assert outside["token_endpoint"] == f"{ISSUER}/oauth/token"


def test_only_what_goes_between_servers_answers_inside(app: App) -> None:
    for path in (
        "/login/",
        "/console/",
        "/account/",
        "/oauth/authorize",
        "/oauth/logout",
        "/setup/",
        "/api/v1/me/",
        "/static/kroniam/app.css",
        "/nada/",
    ):
        response = inside().get(path)
        assert response.status_code == 400, path
        assert "solo para otros servidores" in response.content.decode()
    # A quien llama a la API, en la forma de sus errores.
    assert inside().get("/api/v1/me/").json()["code"] == "internal_address"
    assert inside().get("/health/ready").status_code == 200
    assert inside().get("/oauth/jwks.json").status_code == 200


def test_a_server_uses_the_whole_cycle_inside(app: App) -> None:
    code = app.code(resource=API)
    values = {
        "grant_type": "authorization_code",
        "code": code,
        "redirect_uri": "https://app.example.org/callback",
        "code_verifier": "v" * 64,
        **app.credentials(),
    }
    data = inside().post("/oauth/token", values).json()
    # El issuer sigue siendo el público: el ID Token vale igual.
    assert claims_of(data["id_token"])[1]["iss"] == ISSUER
    seen = inside().post("/oauth/introspect", {"token": data["access_token"], **app.credentials()})
    assert seen.json()["active"]
    bearer = {"Authorization": f"Bearer {data['access_token']}"}
    assert inside().get("/oauth/userinfo", headers=bearer).status_code == 200
    renewed = {"grant_type": "refresh_token", "refresh_token": data["refresh_token"]}
    assert inside().post("/oauth/token", {**renewed, **app.credentials()}).status_code == 200
    revoked = {"token": data["refresh_token"], **app.credentials()}
    assert inside().post("/oauth/revoke", revoked).status_code == 200


def test_an_unknown_host_is_still_rejected() -> None:
    assert Http(HTTP_HOST="evil.example").get("/oauth/jwks.json").status_code == 400
