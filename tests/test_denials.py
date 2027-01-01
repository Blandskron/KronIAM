"""Lo denegado queda en la auditoría, una vez por hora."""

from dataclasses import replace
from datetime import timedelta
from typing import Any

import pytest
from django.db import transaction
from django.test import Client
from django.utils import timezone
from front import Front
from oauth2_provider.settings import oauth2_settings
from pytest_django import Settings
from relying import ISSUER, App

from accounts.models import User
from applications.services import ClientKind, add_client, give
from audit.models import AuditEvent
from authorization import groups, organizations
from authorization.catalog import Permission
from authorization.people import assign_role
from core.models import AttemptCounter
from organizations.models import Organization

pytestmark = pytest.mark.django_db
NOBODY = "00000000-0000-0000-0000-000000000000"
API, OTHER_API = "https://api.notas.example.org", "https://api.tareas.example.org"


@pytest.fixture
def acme(owner: User) -> Organization:
    return organizations.create(owner, "Acme", "acme")


@pytest.fixture
def issuer(owner: User, settings: Settings) -> Any:
    settings.KRONIAM = replace(settings.KRONIAM, public_url=ISSUER)
    settings.ALLOWED_HOSTS = ["*"]
    oauth2_settings.reload()
    yield
    oauth2_settings.reload()


def denied() -> list[tuple[Any, ...]]:
    found = AuditEvent.objects.filter(action="access.denied", outcome="denied").order_by("pk")
    return [(row.actor_id, row.organization_id, row.metadata) for row in found]


def an_hour_later() -> None:
    AttemptCounter.objects.update(expires_at=timezone.now() - timedelta(seconds=1))


def test_a_page_without_permission_is_noted_once_an_hour(
    client: Client, person: User, owner_client: Client
) -> None:
    client = Client()
    client.force_login(person)
    for _ in range(3):
        assert client.get("/console/people/").status_code == 404
    expected = (person.pk, None, {"permission": Permission.USERS_READ})
    assert denied() == [expected]
    # Otro permiso es otro hecho, y pasada la hora vuelve a contar.
    assert client.get("/console/audit/").status_code == 404
    assert denied()[1:] == [(person.pk, None, {"permission": Permission.AUDIT_READ})]
    an_hour_later()
    assert client.get("/console/people/").status_code == 404
    assert denied()[2:] == [expected]
    assert "Acceso denegado" in owner_client.get("/console/audit/").content.decode()


def test_the_api_notes_it_too(person: User, acme: Organization) -> None:
    eva = Front(person)
    path = f"organizations/{acme.pk}/members/"
    for _ in range(2):
        assert eva.refused("get", path, status=404) == "not_found"
        assert eva.refused("get", "people/", status=403) == "permission_denied"
    assert denied() == [
        (person.pk, acme.pk, {"permission": Permission.MEMBERS_READ}),
        (person.pk, None, {"permission": Permission.USERS_READ}),
    ]
    # Lo que no existe no es de nadie.
    eva.refused("get", f"organizations/{NOBODY}/members/", status=404)
    assert len(denied()) == 2


def test_asking_for_more_than_ones_role_gives(
    owner: User, person: User, acme: Organization, client: Client
) -> None:
    """Quien administra una organización intenta quedarse con ella por un grupo."""
    organizations.add_member(owner, acme, person.email)
    assign_role(owner, person, "org.admin", acme)
    heads = groups.create(owner, acme, "Dirección")
    groups.grant(owner, heads, "org.owner")
    path = f"organizations/{acme.pk}/groups/{heads.pk}/members/{person.pk}/"
    assert Front(person).refused("put", path, status=403) == "cannot_delegate"
    beyond = {"permission": Permission.MEMBERS_MANAGE, "beyond_role": True}
    assert denied() == [(person.pk, acme.pk, beyond)]

    # Por la consola es el mismo hecho.
    an_hour_later()
    client.force_login(person)
    page = f"/console/organizations/{acme.pk}/groups/{heads.pk}/"
    client.post(page + "members/", {"choice": str(person.pk)})
    assert denied()[1:] == [(person.pk, acme.pk, beyond)]
    assert not groups.members(owner, heads).exists()


@pytest.mark.usefixtures("issuer")
def test_an_application_without_the_permission(
    owner: User, person: User, acme: Organization
) -> None:
    app = App.create(owner, person)
    application = app.client.application
    service, secret = add_client(owner, application, "Servicio", ClientKind.API, [])
    asked = {"grant_type": "client_credentials", "client_secret": secret}
    asked |= {"client_id": service.client_id, "resource": f"{ISSUER}/api/v1/"}
    bearer = "Bearer " + Client().post("/oauth/token", asked).json()["access_token"]
    url = f"/api/v1/organizations/{acme.pk}/members/"

    # Ni la usa, y después la usa sin que le diera el permiso.
    assert Client().get(url, headers={"authorization": bearer}).status_code == 404
    give(owner, application, acme)
    assert Client().get(url, headers={"authorization": bearer}).status_code == 403

    event = AuditEvent.objects.get(action="access.denied")
    assert (event.actor_type, event.organization_id) == ("anonymous", acme.pk)
    assert (event.target_type, event.target_id) == ("application", str(application.pk))


@pytest.mark.usefixtures("issuer")
def test_a_token_shown_to_another_api(owner: User, person: User) -> None:
    home = Organization.objects.get(is_default=True)
    organizations.add_member(owner, home, person.email)
    app = App.create(owner, person, resource=API)
    other = App.create(owner, person, code="tareas", resource=OTHER_API)
    token = app.tokens(resource=API)["access_token"]
    for _ in range(2):
        assert other.introspect(token).json() == {"active": False}
    assert other.introspect("inventado").json() == {"active": False}
    assert app.introspect(token).json()["active"]

    event = AuditEvent.objects.get(action="token.misdirected")
    assert (event.outcome, event.subject_id) == ("denied", person.pk)
    assert event.target_id == str(other.client.application_id)
    assert event.metadata == {"client_id": app.client.client_id}


def test_the_refused_change_is_undone_and_the_note_stays(
    owner: User, person: User, acme: Organization
) -> None:
    """La nota va en su propia transacción: no se pierde con la del cambio."""
    assert not transaction.get_connection().needs_rollback
    organizations.add_member(owner, acme, person.email)
    assign_role(owner, person, "org.admin", acme)
    path = f"organizations/{acme.pk}/members/{owner.pk}/"
    organizations.add_member(owner, acme, owner.email)
    assign_role(owner, owner, "org.owner", acme)
    Front(person).refused("delete", path, status=403)
    assert organizations.members(owner, acme).filter(user=owner).exists()
    assert len(denied()) == 1
