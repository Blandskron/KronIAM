"""Servicios y agentes que administran KronIAM con su propio token (ADR-32)."""

import re
import time
from collections.abc import Callable, Iterator
from dataclasses import dataclass, replace
from datetime import timedelta
from typing import Any

import pytest
from conftest import PASSWORD
from django.core.exceptions import PermissionDenied
from django.db import IntegrityError, transaction
from django.test import Client as Http
from django.utils import timezone
from front import Agent, Front
from oauth2_provider.settings import oauth2_settings
from pytest_django import Settings
from relying import CALLBACK, ISSUER, ask_as
from smtp_box import Mailbox
from test_api_admin import idle
from test_contract import OPERATIONS, address
from test_crossing import snapshot
from test_email_access import box, turn_on

from account_portal.personal_data import export
from accounts.models import User
from accounts.sessions import AUTHENTICATED_AT
from applications import machines, roles
from applications.administration import set_permissions
from applications.models import Client, ClientPermission
from applications.services import (
    ClientKind,
    add_client,
    give,
    register,
    set_active,
    set_client_enabled,
    withdraw,
)
from audit.models import AuditEvent
from authorization import groups, people
from authorization import organizations as registry
from authorization.models import Group
from capabilities.catalog import INVITATIONS
from core.access import PUBLIC
from organizations.models import Organization

__all__ = ["box"]
pytestmark = pytest.mark.django_db
API = f"{ISSUER}/api/v1/"
NOBODY = "00000000-0000-0000-0000-000000000000"
MEMBERS, APPLICATIONS = "kroniam:members:manage", "kroniam:applications:manage"


@pytest.fixture(autouse=True)
def issuer(owner: User, settings: Settings) -> Iterator[None]:
    settings.KRONIAM = replace(settings.KRONIAM, public_url=ISSUER)
    settings.ALLOWED_HOSTS = ["*"]
    oauth2_settings.reload()
    yield
    oauth2_settings.reload()


@dataclass
class World:
    """Acme, con quien la dirige, una persona más y un agente del que ella responde."""

    owner: User
    acme: Organization
    boss: User
    lia: User
    client: Client
    secret: str

    def allow(self, *codes: str, organization: Organization | None = None) -> None:
        actor = self.owner if organization else self.boss
        set_permissions(actor, organization or self.acme, self.client, codes)

    def agent(self, **extra: Any) -> Agent:
        response = ask_as(self.client, self.secret)
        assert response.status_code == 200, response.content
        return Agent(response.json()["access_token"], **extra)

    def path(self, rest: str = "", organization: Organization | None = None) -> str:
        return f"organizations/{(organization or self.acme).pk}/{rest}"


@pytest.fixture
def world(owner: User) -> World:
    acme = registry.create(owner, "Acme", "acme")
    boss, lia = (_member(owner, acme, name) for name in ("jefe", "lia"))
    people.assign_role(owner, boss, "org.owner", acme)
    operations = register(boss, acme, "operaciones", "Operaciones")
    client, secret = add_client(
        *(boss, operations, "Altas", ClientKind.AGENT, []),
        expires_at=timezone.now() + timedelta(days=30),
        responsible=lia,
        manages_kroniam=True,
    )
    return World(owner, acme, boss, lia, client, secret)


def _member(owner: User, organization: Organization, name: str) -> User:
    person, _, _ = registry.add_member(owner, organization, f"{name}@acme.org", name.title())
    person.set_password(PASSWORD)
    person.status = User.Status.ACTIVE
    person.save()
    return person


def last(action: str) -> AuditEvent:
    return AuditEvent.objects.filter(action=action).order_by("-id")[0]


# Lo que pide el roadmap


def test_it_creates_a_group_only_where_it_was_allowed(world: World) -> None:
    home = Organization.objects.get(is_default=True)
    give(world.owner, world.client.application, home)  # La usa, y no le ha dado nada.
    stranger = registry.create(world.owner, "Otra", "otra")
    agent, sales = world.agent(), {"name": "Ventas"}
    seen = agent.get("machine/")
    assert (seen["client_id"], seen["kind"]) == (world.client.client_id, "agent")
    assert seen["organizations"] == []
    path = world.path("groups/")
    assert agent.refused("post", path, sales, status=403) == "permission_denied"

    world.allow(MEMBERS)

    (given,) = agent.get("machine/")["organizations"]
    assert given["organization"]["id"] == str(world.acme.pk)
    assert given["permissions"] == [MEMBERS, "kroniam:members:read"]
    assert agent.post(path, sales, status=201)["name"] == "Ventas"
    for organization, status in ((home, 403), (stranger, 404)):
        agent.call("post", world.path("groups/", organization), sales, status=status)
    agent.call("post", f"organizations/{NOBODY}/groups/", sales, status=404)
    rows = Group.objects.across_organizations().values_list("name", "organization")
    assert set(rows) == {("Ventas", world.acme.pk)}

    # La auditoría dice que fue él y quién responde de él, también de lo que se le negó.
    made, denied = last("group.created"), last("access.denied")
    for event in (made, denied):
        assert (event.actor_type, event.actor_id) == ("agent", None)
        assert (event.actor_client, event.responsible_id) == (world.client.client_id, world.lia.pk)
    assert made.organization_id == world.acme.pk
    assert (denied.organization_id, denied.outcome) == (stranger.pk, "denied")
    assert denied.metadata == {"permission": MEMBERS}

    # Se retira y deja de poder en el acto, con el mismo token.
    world.allow()
    assert agent.refused("post", path, {"name": "Otro"}, status=403) == "permission_denied"
    assert agent.get("machine/")["organizations"] == []


# Su token


def test_its_token_is_only_for_kroniam(world: World) -> None:
    client, secret, application = world.client, world.secret, world.client.application
    for asked in (None, "https://otra.example.org/", ISSUER, f"{ISSUER}/api/v1", f"{API}me/"):
        response = ask_as(client, secret, asked)
        assert (response.status_code, response.json()["error"]) == (400, "invalid_target"), asked
    # La misma dirección, escrita de otra forma.
    token = ask_as(client, secret, "HTTPS://ID.example.org:443/api/v1/").json()["access_token"]
    assert Agent(token).get("machine/")["name"] == "Altas"

    # No dice nada a la API de su aplicación, ni recibe sus roles.
    api, key = add_client(world.boss, application, "API", ClientKind.API, [])
    form = {"token": token, "client_id": api.client_id, "client_secret": key}
    assert Http().post("/oauth/introspect", form).json() == {"active": False}
    headers = {"Authorization": f"Bearer {token}"}
    assert Http().get("/oauth/userinfo", headers=headers).status_code == 401
    editor = roles.define(world.boss, application, "editor", "Editor")
    with pytest.raises(ValueError, match="no recibe"):
        machines.grant_role(world.boss, client, editor)
    boss = Front(world.boss)
    path = world.path(f"applications/{application.pk}/clients/{client.pk}/roles/editor/")
    assert boss.refused("put", path, status=400) == "invalid"


def test_only_a_machine_administers_and_it_never_changes(world: World) -> None:
    boss, application = Front(world.boss), world.client.application
    clients = world.path(f"applications/{application.pk}/clients/")
    wrong = {"name": "Web", "kind": "web", "redirect_uris": [CALLBACK], "manages_kroniam": True}
    answer = boss.post(clients, wrong, status=400)
    assert set(answer["fields"]) == {"manages_kroniam"}
    made = boss.post(
        clients, {"name": "Tareas", "kind": "service", "manages_kroniam": True}, status=201
    )
    assert made["client"]["manages_kroniam"] is True
    path = f"{clients}{made['client']['id']}/"
    assert boss.refused("patch", path, {"manages_kroniam": False}, status=400) == "invalid"
    web, _ = add_client(world.boss, application, "Web", ClientKind.WEB, [CALLBACK])
    with pytest.raises(IntegrityError), transaction.atomic():
        Client.objects.filter(pk=web.pk).update(manages_kroniam=True)


def test_with_a_session_or_without_it(world: World) -> None:
    world.allow(MEMBERS)
    groups_path = f"/api/v1/{world.path('groups/')}"
    good, wrong = world.agent().bearer, {"Authorization": "Bearer inventado"}
    http = Http()
    http.force_login(world.owner)
    # Su token dice quién es, aunque haya una sesión con más permisos.
    assert http.get("/api/v1/me/", headers=good).json()["code"] == "person_required"
    assert http.get("/api/v1/people/", headers=good).json()["code"] == "person_required"
    made = http.post(groups_path, {"name": "A"}, content_type="application/json", headers=good)
    assert made.status_code == 201
    assert last("group.created").actor_client == world.client.client_id
    # Uno que no vale no estorba a la sesión.
    assert http.get("/api/v1/me/", headers=wrong).json()["email"] == world.owner.email
    assert http.get(groups_path, headers=wrong).status_code == 200

    def refused(path: str, headers: dict[str, str]) -> tuple[int, str, str]:
        answer = Http().get(path, headers=headers)
        return answer.status_code, answer.json()["code"], answer.headers["WWW-Authenticate"]

    where = f'resource_metadata="{ISSUER}/.well-known/oauth-protected-resource/api/v1/"'
    assert refused(groups_path, {}) == (
        *(401, "not_authenticated"),
        f'Bearer realm="kroniam", {where}',
    )
    assert refused(groups_path, wrong) == (
        *(401, "invalid_token"),
        f'Bearer realm="kroniam", error="invalid_token", {where}',
    )
    # Donde solo vale una sesión no se habla de tokens, y lo público no lo mira.
    assert refused("/api/v1/me/", wrong) == (401, "not_authenticated", "Session")
    assert Http().get("/api/v1/auth/", headers=wrong).json()["status"] == "anonymous"
    # Y al revés: una persona no es un agente.
    assert Front(world.owner).refused("get", "machine/", status=403) == "permission_denied"


def test_an_api_only_reads_as_before(world: World) -> None:
    """El cliente API de una aplicación lee el directorio si se lo dan, y nada más."""
    api, key = add_client(world.boss, world.client.application, "API", ClientKind.API, [])
    token = ask_as(api, key).json()["access_token"]
    members, groups_path = (f"/api/v1/{world.path(name)}" for name in ("members/", "groups/"))
    headers = {"Authorization": f"Bearer {token}"}
    assert Http().get(members, headers=headers).json()["code"] == "permission_denied"
    answer = Http().get(groups_path, headers=headers)
    assert (answer.status_code, answer.json()["code"]) == (401, "not_authenticated")
    assert Http().get("/api/v1/machine/", headers=headers).status_code == 401
    # Tampoco le quita su sesión a quien la tiene.
    http = Http()
    http.force_login(world.boss)
    assert http.get(groups_path, headers=headers).status_code == 200


# Lo que puede y lo que no


def test_everything_it_can_do(box: Mailbox, world: World, person: User) -> None:
    """Recorre todas las operaciones que admiten su token: una nueva hay que añadirla aquí."""
    world.allow(MEMBERS, APPLICATIONS)
    agent, base = world.agent(), world.path()
    assert agent.get(base)["permissions"] == [
        *("kroniam:members:read", MEMBERS),
        *("kroniam:applications:read", APPLICATIONS),
    ]
    eva = agent.post(f"{base}members/", {"email": person.email}, status=201)
    assert (eva["member"]["sub"], eva["link"]) == (str(person.pk), None)
    member = f"{base}members/{person.pk}/"
    assert agent.post(f"{member}suspend/")["status"] == "suspended"
    assert agent.post(f"{member}reactivate/")["status"] == "active"
    assert agent.get(member)["sub"] == str(person.pk)
    assert len(agent.get(f"{base}members/")["results"]) == 3

    team = agent.post(f"{base}groups/", {"name": "Ventas"}, status=201)
    group = f"{base}groups/{team['id']}/"
    agent.put(f"{group}members/{person.pk}/")
    assert len(agent.get(f"{group}members/")["results"]) == 1
    agent.delete(f"{group}members/{person.pk}/")
    assert agent.get(group)["name"] == "Ventas"
    assert len(agent.get(f"{base}groups/")["results"]) == 1

    shop = agent.post(f"{base}applications/", {"code": "tienda", "name": "Tienda"}, status=201)
    application = f"{base}applications/{shop['id']}/"
    assert agent.patch(application, {"active": False})["status"] == "disabled"
    assert agent.get(application)["status"] == "disabled"
    assert len(agent.get(f"{base}applications/")["results"]) == 2
    assert len(agent.get(f"{application}organizations/")["results"]) == 1
    permission = {"code": "pedidos:leer", "name": "Leer pedidos"}
    agent.post(f"{application}permissions/", permission, status=201)
    role = {"code": "ventas", "name": "Ventas", "permissions": ["pedidos:leer"]}
    assert agent.post(f"{application}roles/", role, status=201)["permissions"] == ["pedidos:leer"]
    assert len(agent.get(f"{application}permissions/")["results"]) == 1
    assert len(agent.get(f"{application}roles/")["results"]) == 1
    assert agent.get(f"{application}people/")["results"] == []
    assert agent.get(f"{application}groups/")["results"] == []

    web, _ = add_client(world.boss, world.client.application, "Web", ClientKind.WEB, [CALLBACK])
    clients = f"{base}applications/{world.client.application_id}/clients/"
    assert len(agent.get(f"{clients}")["results"]) == 2
    assert agent.post(f"{clients}{web.pk}/disable/")["enabled"] is False
    assert agent.post(f"{clients}{web.pk}/enable/")["enabled"] is True
    assert agent.get(f"{clients}{web.pk}/")["name"] == "Web"
    (row,) = agent.get(f"{base}machines/")["results"]
    assert row["responsible"]["sub"] == str(world.lia.pk)

    turn_on(INVITATIONS)
    invited = agent.post(f"{base}invitations/", {"email": "nueva@x.org"}, status=201)
    # El enlace sale por correo: el agente no lo ve.
    assert (invited["link"], len(box.messages)) == (None, 1)
    (waiting,) = agent.get(f"{base}invitations/")["results"]
    agent.delete(f"{base}invitations/{waiting['id']}/")
    agent.get("machine/")

    assert agent.called == {(route, method) for route, method, rule in OPERATIONS if rule.machines}
    # Todo lo que cambió está a su nombre.
    changes = AuditEvent.objects.filter(actor_type="agent").exclude(outcome="denied")
    assert changes.count() > 12
    assert set(changes.values_list("responsible_id", flat=True)) == {world.lia.pk}


def test_everything_it_can_not(world: World) -> None:
    """Con todos los permisos que se le pueden dar, nada de lo que confirma una persona."""
    world.allow(MEMBERS, APPLICATIONS)
    agent = world.agent()
    before, codes = snapshot(), []
    for route, method, rule in OPERATIONS:
        if rule.access == PUBLIC or rule.machines:
            continue
        # La organización existe y es la suya: no es un 404 lo que le para.
        path = address(route.replace("<uuid:organization_id>", str(world.acme.pk)))
        codes.append(agent.refused(method, path, {}, status=403))
        expected = "approval_required" if rule.grantable else "person_required"
        assert codes[-1] == expected, (method, path)
    assert codes.count("approval_required") > 10
    assert codes.count("person_required") > 50
    assert snapshot() == before


def test_no_credential_goes_through_it(world: World, person: User) -> None:
    """Un enlace para entrar o para unirse abre una cuenta: solo lo recibe una persona."""
    world.allow(MEMBERS)
    agent = world.agent()
    answer = agent.refused("post", world.path("members/"), {"email": "nueva@x.org"}, status=403)
    assert answer == "approval_required"
    assert not User.objects.filter(email="nueva@x.org").exists()
    # Sin correo, la invitación se la enseñaría a quien invita.
    turn_on(INVITATIONS)
    path = world.path("invitations/")
    body = {"email": "nueva@x.org"}
    assert agent.refused("post", path, body, status=403) == "approval_required"
    assert agent.get(path)["results"] == []


def test_it_does_not_reach_who_has_a_role_it_can_not_give(world: World) -> None:
    world.allow(MEMBERS)
    agent = world.agent()
    path = world.path(f"members/{world.boss.pk}/suspend/")
    assert agent.refused("post", path, status=403) == "cannot_delegate"
    command = groups.create(world.boss, world.acme, "Mando")
    groups.grant(world.boss, command, "org.admin")
    path = world.path(f"groups/{command.pk}/members/{world.lia.pk}/")
    assert agent.refused("put", path, status=403) == "cannot_delegate"
    assert last("access.denied").metadata == {"permission": MEMBERS, "beyond_role": True}
    assert last("access.denied").actor_client == world.client.client_id


# Hasta cuándo


@pytest.mark.parametrize(
    "end",
    [
        lambda w: set_client_enabled(w.boss, w.client, enabled=False),
        lambda w: Client.objects.filter(pk=w.client.pk).update(expires_at=timezone.now()),
        lambda w: set_active(w.boss, w.client.application, active=False),
        lambda w: registry.set_member_status(w.boss, w.acme, w.lia, active=False),
        lambda w: registry.set_status(w.owner, w.acme, active=False),
    ],
    ids=["desactivado", "caducado", "su aplicación", "su responsable", "su organización"],
)
def test_when_it_ends_its_token_is_nobody(world: World, end: Callable[[World], Any]) -> None:
    world.allow(MEMBERS)
    agent, path = world.agent(), world.path("groups/")
    agent.get(path)
    end(world)
    assert agent.refused("get", path, status=401) == "invalid_token"
    assert agent.refused("get", "machine/", status=401) == "invalid_token"


def test_an_organization_that_leaves_takes_back_what_it_gave(world: World) -> None:
    other = registry.create(world.owner, "Otra", "otra")
    application, path = world.client.application, world.path("groups/", other)
    give(world.owner, application, other)
    world.allow(MEMBERS, organization=other)
    agent = world.agent()
    agent.get(path)
    registry.set_status(world.owner, other, active=False)
    assert agent.refused("get", path, status=404) == "not_found"
    registry.set_status(world.owner, other, active=True)
    agent.get(path)

    withdraw(world.owner, application, other)
    assert agent.refused("get", path, status=404) == "not_found"
    assert not ClientPermission.objects.exists()
    # Al volver a usarla no recupera nada.
    give(world.owner, application, other)
    assert agent.refused("get", path, status=403) == "permission_denied"


# Quién lo decide


def test_who_says_what_it_can(world: World) -> None:
    boss, admin = Front(world.boss), _member(world.owner, world.acme, "admin")
    people.assign_role(world.owner, admin, "org.admin", world.acme)
    machines_path = world.path("machines/")
    (row,) = boss.get(machines_path)["results"]
    assert (row["id"], row["permissions"]) == (world.client.pk, [])
    assert row["responsible"] == {
        **{"sub": str(world.lia.pk), "email": world.lia.email, "name": "Lia"}
    }
    path = f"{machines_path}{world.client.pk}/permissions/"
    body = {"permissions": [MEMBERS]}
    # Hace falta poder conceder roles, y la contraseña reciente.
    assert Front(admin).refused("put", path, body, status=403) == "permission_denied"
    idle(boss, 11)
    assert boss.refused("put", path, body, status=403) == "confirmation_required"
    boss = Front(world.boss)
    both = [MEMBERS, "kroniam:members:read"]
    assert boss.put(path, body, status=200)["permissions"] == both
    event = last("client.permissions_changed")
    assert (event.actor_id, event.organization_id) == (world.boss.pk, world.acme.pk)
    added = {"added": " ".join(both), "removed": ""}
    assert event.metadata == {"client_id": world.client.client_id, **added}
    # Repetirlo no cambia nada ni lo anota.
    boss.put(path, body, status=200)
    assert last("client.permissions_changed") == event

    # Lo que nunca se le da, y lo que no es un servicio o un agente de estos.
    for wrong in ("kroniam:roles:assign", "kroniam:policies:manage", "kroniam:users:read", "x"):
        assert boss.refused("put", path, {"permissions": [wrong]}, status=400) == "invalid"
    web, _ = add_client(world.boss, world.client.application, "Web", ClientKind.WEB, [CALLBACK])
    other = f"{machines_path}{web.pk}/permissions/"
    assert boss.refused("put", other, body, status=404) == "not_found"
    with pytest.raises(PermissionDenied):
        set_permissions(world.boss, world.acme, web, [MEMBERS])
    with pytest.raises(PermissionDenied):
        set_permissions(admin, world.acme, world.client, [MEMBERS])


def test_another_organization_sees_it_without_its_responsible(world: World) -> None:
    other = registry.create(world.owner, "Otra", "otra")
    path = world.path("machines/", other)
    ana = Front(world.owner)
    assert ana.get(path)["results"] == []
    give(world.owner, world.client.application, other)
    (row,) = ana.get(path)["results"]
    assert (row["name"], row["responsible"]) == ("Altas", None)
    ana.put(f"{path}{world.client.pk}/permissions/", {"permissions": [APPLICATIONS]}, status=200)
    # Cada una ve lo suyo.
    assert ana.get(world.path("machines/"))["results"][0]["permissions"] == []
    found = world.agent().get("machine/")["organizations"]
    assert [one["organization"]["slug"] for one in found] == ["otra"]


def test_a_service_is_told_apart_and_answers_for_itself(world: World) -> None:
    service, secret = add_client(
        *(world.boss, world.client.application, "Tareas", ClientKind.SERVICE, []),
        manages_kroniam=True,
    )
    set_permissions(world.boss, world.acme, service, [MEMBERS])
    agent = Agent(ask_as(service, secret).json()["access_token"])
    agent.post(world.path("groups/"), {"name": "Noche"}, status=201)
    event = last("group.created")
    assert (event.actor_type, event.actor_client) == ("service", service.client_id)
    assert event.responsible_id is None


# Lo que se ve


def test_the_audit_finds_what_it_did(world: World) -> None:
    world.allow(MEMBERS)
    world.agent().post(world.path("groups/"), {"name": "Ventas"}, status=201)
    ana = Front(world.owner)
    for query in (f"actor_client={world.client.client_id}", f"responsible_id={world.lia.pk}"):
        (row,) = ana.get(f"audit-events/?{query}")["results"]
        assert (row["action"], row["actor_type"]) == ("group.created", "agent")
    http = Http()
    http.force_login(world.owner)
    page = "/console/audit/"
    named = f"Altas · agente de {world.lia.email}"
    listing = http.get(page, {"responsible_id": world.lia.email}).content.decode()
    assert named in listing
    assert "Grupo creado" in listing
    detail = http.get(f"{page}{row['id']}/").content.decode()
    assert named in detail
    assert world.client.client_id in detail

    # Quien responde de él se lo lleva con sus datos, sin lo que dice de otros.
    mine = [e for e in export(world.lia)["activity"] if e["by_my_agent"]]
    assert [(e["action"], e["by_me"], "details" in e) for e in mine] == [
        ("group.created", False, False)
    ]


def test_the_console_creates_it_and_says_what_it_can(world: World) -> None:
    http = Http()
    http.force_login(world.boss)
    session = http.session
    session[AUTHENTICATED_AT] = int(time.time())
    session.save()
    application = world.client.application
    base = f"/console/applications/{application.pk}/clients/"
    form = {"name": "Noche", "kind": "web", "redirects": CALLBACK, "manages_kroniam": "on"}
    page = http.post(f"{base}new/", form).content.decode()
    assert "Solo lo administra un servicio o un agente." in page
    page = http.post(f"{base}new/", form | {"kind": "service", "redirects": ""}).content.decode()
    assert f"resource={API}" in page
    assert "Todavía no puede nada" in page
    service = Client.objects.get(name="Noche")
    assert service.manages_kroniam
    assert "administra KronIAM" in http.get(f"/console/applications/{application.pk}/").text

    page = http.get(f"{base}{service.pk}/").text
    assert 'id="machine-permissions-title"' in page
    assert 'id="machine-roles-title"' not in page
    organization = f"/console/organizations/{world.acme.pk}/"
    change = f"{organization}machines/{service.pk}/"
    assert f'href="{change}"' in page

    assert "Nada todavía" in http.get(organization).text
    chosen = {"members": MEMBERS, "applications": "kroniam:applications:read"}
    assert http.post(change, chosen)["Location"] == organization
    page = http.get(organization).text
    expected = "Gestionar los miembros y los grupos, ver las aplicaciones y quién tiene sus roles"
    assert expected in page
    assert expected in http.get(f"{base}{service.pk}/").text
    picked = re.findall(r'<option value="([^"]+)" selected>', http.get(change).text)
    assert picked == list(chosen.values())
    # Un valor que no está en la lista no pasa.
    assert http.post(change, {"members": "kroniam:roles:assign"}).status_code == 200
    http.post(change, {"members": "nothing", "applications": "nothing"})
    assert not ClientPermission.objects.exists()


def test_the_console_warns_about_one_of_another_organization(world: World) -> None:
    other = registry.create(world.owner, "Otra", "otra")
    give(world.owner, world.client.application, other)
    http = Http()
    http.force_login(world.owner)
    page = http.get(f"/console/organizations/{other.pk}/machines/{world.client.pk}/").text
    assert "Acme: allí guardan su secreto" in page
    stranger = registry.create(world.owner, "Tercera", "tercera")
    path = f"/console/organizations/{stranger.pk}/machines/{world.client.pk}/"
    assert http.get(path).status_code == 404
    # Quien la administra sin poder conceder roles ve qué puede, y no lo cambia.
    admin = _member(world.owner, world.acme, "admin")
    people.assign_role(world.owner, admin, "org.admin", world.acme)
    http.force_login(admin)
    page = http.get(f"/console/organizations/{world.acme.pk}/").text
    assert "Servicios y agentes que la administran" in page
    assert "/machines/" not in page
    path = f"/console/organizations/{world.acme.pk}/machines/{world.client.pk}/"
    assert http.get(path).status_code == 404
