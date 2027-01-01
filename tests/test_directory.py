"""Directorio de miembros para aplicaciones (T5-08): credenciales de cliente y permiso por
organización."""

from collections.abc import Iterator
from dataclasses import replace
from typing import Any

import pytest
from django.core.exceptions import PermissionDenied
from django.test import Client as Http
from oauth2_provider.settings import oauth2_settings
from pytest_django import Settings
from relying import ISSUER, App

from accounts.models import User
from applications.models import ApplicationPermission, Client
from applications.services import (
    ClientKind,
    add_client,
    give,
    grant_permission,
    revoke_permission,
    set_client_enabled,
    withdraw,
)
from audit.models import AuditEvent
from authorization import organizations as registry
from authorization.catalog import Permission
from authorization.people import assign_role
from organizations.models import Membership, Organization

pytestmark = pytest.mark.django_db
INTERNAL = "http://kroniam:8000"
AUDIENCE = f"{ISSUER}/api/v1/"
READ = Permission.MEMBERS_READ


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
def acme(owner: User) -> Organization:
    acme = registry.create(owner, "Acme", "acme")
    for email in ("ana@acme.org", "bea@acme.org", "cris@acme.org"):
        person, _, _ = registry.add_member(owner, acme, email, email.split("@")[0].title())
        person.status = User.Status.ACTIVE
        person.save(update_fields=["status"])
    return acme


@pytest.fixture
def api(owner: User, person: User, acme: Organization) -> tuple[Client, str, App]:
    """La API de Notas, que Acme usa."""
    app = App.create(owner, person)
    application = app.client.application
    give(owner, application, acme)
    client, secret = add_client(owner, application, "Servicio", ClientKind.API, [])
    return client, secret, app


def token(client: Client, secret: str, **extra: str) -> Any:
    values = {"grant_type": "client_credentials", "client_id": client.client_id}
    return Http().post("/oauth/token", values | {"client_secret": secret} | extra)


def members(value: str, organization: Organization, http: Http | None = None) -> Any:
    url = f"/api/v1/organizations/{organization.pk}/members/"
    return (http or Http()).get(url, headers={"Authorization": f"Bearer {value}"})


def access_token(api: tuple[Client, str, App]) -> str:
    client, secret, _ = api
    response = token(client, secret)
    assert response.status_code == 200, response.content
    value: str = response.json()["access_token"]
    return value


def test_an_api_gets_a_token_only_for_kroniam(api: tuple[Client, str, App]) -> None:
    client, secret, _ = api
    data = token(client, secret).json()

    assert (data["token_type"], data["expires_in"], data["scope"]) == ("Bearer", 600, "")
    assert "refresh_token" not in data
    assert "id_token" not in data
    assert token(client, secret, resource=AUDIENCE).status_code == 200
    assert token(client, secret, resource="https://otra.example.org/").json()["error"] == (
        "invalid_target"
    )
    assert token(client, secret, scope="openid").json()["error"] == "invalid_scope"
    assert token(client, "mal").status_code == 401


def test_only_an_api_uses_client_credentials(api: tuple[Client, str, App]) -> None:
    _, _, app = api
    answer = token(app.client, app.secret)
    assert answer.json()["error"] == "unauthorized_client"


def test_nothing_without_the_organization_permission(
    owner: User, api: tuple[Client, str, App], acme: Organization
) -> None:
    value = access_token(api)
    assert members(value, acme).status_code == 403

    grant_permission(owner, acme, api[0].application, READ)

    response = members(value, acme)
    assert response.status_code == 200
    rows = response.json()["results"]
    assert [row["email"] for row in rows] == ["ana@acme.org", "bea@acme.org", "cris@acme.org"]
    assert set(rows[0]) == {"sub", "name", "email", "status"}
    ana = User.objects.get(email="ana@acme.org")
    assert rows[0] == {"sub": str(ana.pk), "name": "Ana", "email": ana.email, "status": "active"}
    event = AuditEvent.objects.get(action="application.permission_granted")
    assert event.metadata == {"permission": READ}


def test_another_organization_is_not_found(
    owner: User, api: tuple[Client, str, App], acme: Organization
) -> None:
    grant_permission(owner, acme, api[0].application, READ)
    value = access_token(api)
    other = registry.create(owner, "Otra", "otra")
    registry.add_member(owner, other, "zoe@otra.org")

    assert members(value, other).status_code == 404
    missing = Organization(pk="00000000-0000-0000-0000-000000000000")
    assert members(value, missing).status_code == 404
    # La de por defecto usa la aplicación, pero no le dio el permiso.
    assert members(value, Organization.objects.get(is_default=True)).status_code == 403


def test_the_permission_ends_with_the_use(
    owner: User, api: tuple[Client, str, App], acme: Organization
) -> None:
    application = api[0].application
    grant_permission(owner, acme, application, READ)
    value = access_token(api)

    withdraw(owner, application, acme)

    assert members(value, acme).status_code == 404
    assert not ApplicationPermission.objects.exists()
    give(owner, application, acme)
    assert members(value, acme).status_code == 403


def test_revoking_and_suspending_stop_it(
    owner: User, api: tuple[Client, str, App], acme: Organization
) -> None:
    application = api[0].application
    grant_permission(owner, acme, application, READ)
    value = access_token(api)

    registry.set_status(owner, acme, active=False)
    assert members(value, acme).status_code == 403
    registry.set_status(owner, acme, active=True)
    assert members(value, acme).status_code == 200

    revoke_permission(owner, acme, application, READ)
    assert members(value, acme).status_code == 403


def test_the_directory_shows_status_and_hides_who_left(
    owner: User, api: tuple[Client, str, App], acme: Organization
) -> None:
    grant_permission(owner, acme, api[0].application, READ)
    ana, bea, cris = (User.objects.get(email=f"{n}@acme.org") for n in ("ana", "bea", "cris"))
    registry.set_member_status(owner, acme, ana, active=False)
    registry.remove_member(owner, acme, bea)
    cris.status = User.Status.SUSPENDED
    cris.save(update_fields=["status"])

    rows = members(access_token(api), acme).json()["results"]

    assert {row["email"]: row["status"] for row in rows} == {
        "ana@acme.org": "suspended",
        "cris@acme.org": "suspended",
    }


def test_it_is_paginated(owner: User, api: tuple[Client, str, App], acme: Organization) -> None:
    grant_permission(owner, acme, api[0].application, READ)
    value = access_token(api)
    url = f"/api/v1/organizations/{acme.pk}/members/?page_size=2"
    first = Http().get(url, headers={"Authorization": f"Bearer {value}"}).json()
    assert len(first["results"]) == 2
    second = Http().get(first["next"], headers={"Authorization": f"Bearer {value}"}).json()
    assert [row["email"] for row in second["results"]] == ["cris@acme.org"]


def test_a_person_token_is_not_enough(
    owner: User,
    owner_client: Http,
    api: tuple[Client, str, App],
    acme: Organization,
) -> None:
    grant_permission(owner, acme, api[0].application, READ)
    url = f"/api/v1/organizations/{acme.pk}/members/"
    # Una persona administra con su sesión y su rol, nunca con el token de una aplicación.
    assert owner_client.get(url).status_code == 200
    assert Http().get(url).status_code == 401
    assert Http().get(url).headers["WWW-Authenticate"].startswith('Bearer realm="kroniam"')
    assert members("inventado", acme).status_code == 401

    # El token de una persona, ni siquiera de la misma aplicación.
    _, _, app = api
    home = Organization.objects.get(is_default=True)
    Membership.objects.create(user=app.user, organization=home, status="active")
    assert members(app.tokens()["access_token"], acme).status_code == 401


def test_a_service_token_is_not_a_person(api: tuple[Client, str, App]) -> None:
    value = access_token(api)
    _, _, app = api
    assert app.userinfo(value).status_code == 401
    assert app.introspect(value).json() == {"active": False}


def test_a_disabled_client_loses_it(
    owner: User, api: tuple[Client, str, App], acme: Organization
) -> None:
    grant_permission(owner, acme, api[0].application, READ)
    value = access_token(api)
    set_client_enabled(owner, api[0], False)
    assert members(value, acme).status_code == 401


def test_it_answers_inside(owner: User, api: tuple[Client, str, App], acme: Organization) -> None:
    grant_permission(owner, acme, api[0].application, READ)
    inside = Http(HTTP_HOST="kroniam:8000")
    client, secret, _ = api
    values = {"grant_type": "client_credentials", "client_id": client.client_id}
    value = inside.post("/oauth/token", values | {"client_secret": secret}).json()["access_token"]
    assert members(value, acme, inside).status_code == 200


def test_only_who_has_both_permissions_gives_it(
    owner: User, person: User, api: tuple[Client, str, App], acme: Organization
) -> None:
    registry.add_member(owner, acme, person.email)
    assign_role(owner, person, "org.admin", acme)
    application = api[0].application
    grant_permission(person, acme, application, READ)
    assert ApplicationPermission.objects.count() == 1

    stranger = registry.create(owner, "Ajena", "ajena")
    with pytest.raises(PermissionDenied):
        grant_permission(person, stranger, application, READ)
    with pytest.raises(PermissionDenied):
        # Otra organización que no la usa, aunque quien lo pida pueda todo.
        grant_permission(owner, stranger, application, READ)
    with pytest.raises(ValueError, match="not a valid"):
        grant_permission(owner, acme, application, "kroniam:users:manage")


def test_the_console_gives_and_takes_the_directory(
    owner: User, owner_client: Http, api: tuple[Client, str, App], acme: Organization
) -> None:
    application = api[0].application
    page = owner_client.get(f"/console/organizations/{acme.pk}/").content.decode()
    assert "Aplicaciones que usa" in page
    assert "no lee el directorio" in page

    url = f"/console/organizations/{acme.pk}/applications/{application.pk}/directory/"
    owner_client.post(url, {"allow": "1"})
    assert ApplicationPermission.objects.count() == 1
    owner_client.post(url, {"allow": "0"})
    assert not ApplicationPermission.objects.exists()

    foreign = f"/console/organizations/{acme.pk}/applications/{acme.pk}/directory/"
    assert owner_client.post(foreign, {"allow": "1"}).status_code == 404
