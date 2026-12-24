"""Recursos y audiencia: forma canónica, ``resource`` obligatorio y RFC 9728 (T6-05)."""

from collections.abc import Iterator
from dataclasses import replace
from io import StringIO
from pathlib import Path

import pytest
from django.core.exceptions import ValidationError
from django.core.management import CommandError, call_command
from django.db import IntegrityError, transaction
from django.test import Client as Http
from oauth2_provider.models import AccessToken
from oauth2_provider.settings import oauth2_settings
from pytest_django import Settings
from relying import ISSUER, App, params_of

from accounts.models import User
from applications.models import Application
from applications.services import register, set_requires_resource
from applications.uris import canonical
from organizations.models import Membership, Organization

pytestmark = pytest.mark.django_db
RESOURCE = "https://mcp.example.org/Tareas"


@pytest.fixture(autouse=True)
def issuer(owner: User, person: User, settings: Settings) -> Iterator[None]:
    settings.KRONIAM = replace(settings.KRONIAM, public_url=ISSUER)
    home = Organization.objects.get(is_default=True)
    Membership.objects.create(user=person, organization=home, status="active")
    oauth2_settings.reload()
    yield
    oauth2_settings.reload()


@pytest.fixture
def mcp(owner: User, person: User) -> App:
    app = App.create(owner, person, resource=RESOURCE)
    set_requires_resource(owner, app.client.application, True)
    app.client.refresh_from_db()
    return app


@pytest.mark.parametrize(
    ("written", "stored"),
    [
        ("HTTPS://Api.Example.ORG:443/V1", "https://api.example.org/V1"),
        ("https://api.example.org", "https://api.example.org"),
        ("https://api.example.org/", "https://api.example.org/"),
        ("https://api.example.org:8443/?A=B", "https://api.example.org:8443/?A=B"),
        ("http://LOCALHOST:80/x", "http://localhost/x"),
        ("http://[::1]:9000/x", "http://[::1]:9000/x"),
        # Lo que no es un recurso no se arregla: no coincidirá con ninguno.
        ("https://api.example.org\n", "https://api.example.org\n"),
        ("https://Yo@api.example.org/", "https://Yo@api.example.org/"),
        ("nada", "nada"),
        ("", ""),
    ],
)
def test_the_canonical_form(written: str, stored: str) -> None:
    assert canonical(written) == stored
    assert canonical(stored) == stored


def test_it_is_stored_canonical_and_only_once(owner: User) -> None:
    home = Organization.objects.get(is_default=True)
    first = register(owner, home, "uno", "Uno", "https://API.example.org:443/x")
    assert first.resource == "https://api.example.org/x"
    with pytest.raises(ValidationError, match="Ya lo usa"):
        register(owner, home, "dos", "Dos", "https://api.EXAMPLE.org/x")
    register(owner, home, "tres", "Tres", "https://api.example.org/x/")


def test_one_registered_before_keeps_its_form(owner: User, person: User, tmp_path: Path) -> None:
    """Sus APIs comparan ``aud`` con lo que ya reciben: no cambia al actualizar."""
    app = App.create(owner, person, resource="https://api.example.org/x")
    old = "https://API.example.org:443/x"
    Application.objects.across_organizations().filter(code="notas").update(resource=old)
    home = Organization.objects.get(is_default=True)
    with pytest.raises(ValidationError, match="Ya lo usa"):
        register(owner, home, "dos", "Dos", "https://api.example.org/x")

    app.client.refresh_from_db()
    value = app.tokens(resource="https://api.example.org/x")["access_token"]
    assert app.introspect(value).json()["aud"] == [old]

    path = tmp_path / "notas.toml"
    path.write_text('code = "notas"\nname = "Notas"\nresource = "https://api.example.org/x"\n')
    out = StringIO()
    call_command("register_application", str(path), stdout=out)
    assert out.getvalue().startswith("Sin cambios.")
    assert Application.objects.across_organizations().get(code="notas").resource == old


def test_the_same_resource_written_otherwise(mcp: App) -> None:
    other = "HTTPS://MCP.example.org:443/Tareas"
    data = mcp.token(mcp.code(resource=other), resource=other).json()
    assert mcp.introspect(data["access_token"]).json()["aud"] == [RESOURCE]
    again = mcp.refresh(data["refresh_token"], resource=other).json()
    assert mcp.introspect(again["access_token"]).json()["aud"] == [RESOURCE]
    for wrong in (RESOURCE.lower(), RESOURCE + "/", "https://otra.example.org/Tareas"):
        assert params_of(mcp.ask(resource=wrong))["error"] == "invalid_target"


def test_without_resource_there_is_no_token(owner: User, mcp: App) -> None:
    for asked in (None, ""):
        answer = params_of(mcp.ask(resource=asked))
        assert (answer["error"], answer["iss"]) == ("invalid_target", ISSUER)
    # Al canjear basta con el del código.
    assert mcp.token(mcp.code(resource=RESOURCE)).status_code == 200


def test_requiring_it_reaches_what_was_already_issued(owner: User, person: User) -> None:
    app = App.create(owner, person, resource=RESOURCE)
    code, renewal = app.code(), app.tokens()["refresh_token"]
    set_requires_resource(owner, app.client.application, True)
    before = AccessToken.objects.count()
    for response in (app.token(code), app.refresh(renewal)):
        assert (response.status_code, response.json()["error"]) == (400, "invalid_target")
    assert AccessToken.objects.count() == before


def test_it_is_optional_and_needs_a_resource(owner: User, person: User, tmp_path: Path) -> None:
    app = App.create(owner, person)
    assert app.token(app.code()).status_code == 200
    with pytest.raises(ValidationError):
        set_requires_resource(owner, app.client.application, True)
    with pytest.raises(IntegrityError), transaction.atomic():
        Application.objects.across_organizations().update(requires_resource=True)
    path = tmp_path / "x.toml"
    text = 'code = "tareas"\nname = "T"\nrequires_resource = true\n'
    path.write_text(text)
    with pytest.raises(CommandError, match="exigirlo"):
        call_command("register_application", str(path))
    path.write_text(text + f'resource = "{RESOURCE}"\n')
    call_command("register_application", str(path), stdout=StringIO())
    assert Application.objects.across_organizations().get(code="tareas").requires_resource


def test_the_console_requires_it(owner_client: Http, owner: User, person: User) -> None:
    application = App.create(owner, person, resource=RESOURCE).client.application
    page = f"/console/applications/{application.pk}/"
    for value, expected in (("1", True), ("0", False)):
        owner_client.post(f"{page}requires-resource/", {"required": value})
        application.refresh_from_db()
        assert application.requires_resource is expected


def test_the_api_says_who_issues_its_tokens() -> None:
    home = Organization.objects.get(is_default=True)
    answer = Http().get(f"/api/v1/organizations/{home.pk}/members/")
    assert answer.status_code == 401
    where = f"{ISSUER}/.well-known/oauth-protected-resource/api/v1/"
    assert answer.headers["WWW-Authenticate"] == (
        f'Bearer realm="kroniam", resource_metadata="{where}"'
    )
    response = Http().get(where.removeprefix(ISSUER))
    data = response.json()
    assert (data["resource"], data["authorization_servers"]) == (f"{ISSUER}/api/v1/", [ISSUER])
    assert data["bearer_methods_supported"] == ["header"]
    assert response.headers["Access-Control-Allow-Origin"] == "*"


def test_without_a_public_url_there_is_no_metadata(settings: Settings) -> None:
    settings.KRONIAM = replace(settings.KRONIAM, public_url=None)
    assert Http().get("/.well-known/oauth-protected-resource/api/v1/").status_code == 404
    home = Organization.objects.get(is_default=True)
    answer = Http().get(f"/api/v1/organizations/{home.pk}/members/")
    assert answer.headers["WWW-Authenticate"] == 'Bearer realm="kroniam"'
