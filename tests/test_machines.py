"""Cuentas de servicio y agentes: identidad propia para llamar a la API de una aplicación
(T6-01, T6-04)."""

from collections.abc import Iterator
from dataclasses import replace
from datetime import timedelta
from io import StringIO
from pathlib import Path
from typing import Any

import pytest
from django.core.exceptions import PermissionDenied, ValidationError
from django.core.management import CommandError, call_command
from django.db import IntegrityError, transaction
from django.test import Client as Http
from django.utils import timezone
from oauth2_provider.models import AccessToken
from oauth2_provider.settings import oauth2_settings
from pytest_django import Settings
from relying import ISSUER, App

from account_portal.personal_data import export
from accounts.models import User
from applications import machines, roles
from applications.models import Client, ClientRole
from applications.services import (
    SECRET_OVERLAP,
    ClientKind,
    add_client,
    forget_previous_secret,
    register,
    renew_secret,
    set_active,
    set_client_enabled,
    withdraw,
)
from audit.models import AuditEvent
from authorization import organizations as registry
from authorization import people
from oidc.validator import _still_the_same
from organizations.models import Membership, Organization

pytestmark = pytest.mark.django_db
RESOURCE = "https://api.notas.example.org/"
INACTIVE = {"active": False}


@pytest.fixture(autouse=True)
def issuer(owner: User, settings: Settings) -> Iterator[None]:
    settings.KRONIAM = replace(settings.KRONIAM, public_url=ISSUER)
    oauth2_settings.reload()
    yield
    oauth2_settings.reload()


@pytest.fixture
def home(owner: User) -> Organization:
    return Organization.objects.get(is_default=True)


@pytest.fixture
def notes(owner: User, person: User, home: Organization) -> App:
    """Notas, con API. Quien pregunta por los tokens es su cliente web."""
    Membership.objects.create(user=person, organization=home, status="active")
    return App.create(owner, person, resource=RESOURCE)


@pytest.fixture
def service(owner: User, notes: App) -> tuple[Client, str]:
    return add_client(owner, notes.client.application, "Tareas", ClientKind.SERVICE, [])


@pytest.fixture
def agent(owner: User, person: User, notes: App) -> tuple[Client, str]:
    return add_client(
        *(owner, notes.client.application, "Asistente", ClientKind.AGENT, []),
        expires_at=timezone.now() + timedelta(days=30),
        responsible=person,
    )


def ask(client: Client, secret: str, **changes: str | None) -> Any:
    values = {
        "grant_type": "client_credentials",
        "client_id": client.client_id,
        "client_secret": secret,
        "resource": RESOURCE,
    } | changes
    return Http().post("/oauth/token", {k: v for k, v in values.items() if v is not None})


def token(pair: tuple[Client, str]) -> str:
    response = ask(*pair)
    assert response.status_code == 200, response.content
    value: str = response.json()["access_token"]
    return value


# Emisión


def test_a_service_calls_the_api_as_itself(
    owner: User, notes: App, service: tuple[Client, str], home: Organization
) -> None:
    data = ask(*service).json()
    assert (data["token_type"], data["expires_in"], data["scope"]) == ("Bearer", 600, "")
    assert not {"refresh_token", "id_token"} & set(data)

    answer = notes.introspect(data["access_token"]).json()
    issued = {name: answer.pop(name) for name in ("iat", "exp")}
    assert issued["exp"] - issued["iat"] in range(598, 602)
    assert answer == {
        "active": True,
        "iss": ISSUER,
        "sub": service[0].client_id,
        "subject_type": "service",
        "aud": [RESOURCE],
        "client_id": service[0].client_id,
        "scope": "",
        "organization": str(home.pk),
        "roles": [],
        "permissions": [],
    }


def test_a_person_is_told_apart(notes: App) -> None:
    value = notes.tokens(resource=RESOURCE)["access_token"]
    answer = notes.introspect(value).json()
    assert (answer["subject_type"], answer["sub"]) == ("person", str(notes.user.pk))


def test_only_for_the_resource_of_its_application(
    owner: User, person: User, service: tuple[Client, str]
) -> None:
    other = App.create(owner, person, code="otra", resource="https://otra.example.org/")
    for asked in ("https://otra.example.org/", f"{ISSUER}/api/v1/", RESOURCE + "x", "nada", None):
        response = ask(*service, resource=asked)
        assert response.status_code == 400, asked
        assert response.json()["error"] == "invalid_target", asked
    assert not AccessToken.objects.exists()
    assert other.introspect(token(service)).json() == INACTIVE


def test_no_scopes_and_no_other_flow(service: tuple[Client, str], notes: App) -> None:
    assert ask(*service, scope="openid").json()["error"] == "invalid_scope"
    assert ask(service[0], "mal").status_code == 401
    machine = App(service[0], service[1], notes.user)
    assert machine.token("inventado").json()["error"] in {"unauthorized_client", "invalid_grant"}
    assert machine.ask().status_code == 400


def test_it_is_not_a_person_nor_a_way_into_kroniam(
    service: tuple[Client, str], notes: App, home: Organization
) -> None:
    value = token(service)
    headers = {"Authorization": f"Bearer {value}"}
    assert notes.userinfo(value).status_code == 401
    url = f"/api/v1/organizations/{home.pk}/members/"
    assert Http().get(url, headers=headers).status_code == 401
    assert Http().get("/api/v1/me/", headers=headers).status_code == 401
    assert Http().get("/console/", headers=headers).status_code == 302


def test_it_cannot_ask_about_the_tokens_of_others(service: tuple[Client, str], notes: App) -> None:
    value = notes.tokens(resource=RESOURCE)["access_token"]
    machine = App(service[0], service[1], notes.user)
    assert machine.introspect(value).status_code == 401
    assert machine.introspect(token(service)).status_code == 401


# Dejar de valer


def test_a_new_secret_ends_what_was_issued(
    owner: User, notes: App, service: tuple[Client, str]
) -> None:
    client, old = service
    value = token(service)
    new = renew_secret(owner, client)
    assert notes.introspect(value).json() == INACTIVE
    assert ask(client, old).status_code == 401
    assert notes.introspect(token((client, new))).json()["active"]


def test_a_secret_is_renewed_without_a_cut(
    owner: User, notes: App, service: tuple[Client, str]
) -> None:
    client, first = service
    value = token(service)
    second = renew_secret(owner, client, SECRET_OVERLAP)
    assert notes.introspect(value).json()["active"]
    for secret in (first, second):
        assert ask(client, secret).status_code == 200
    event = AuditEvent.objects.filter(action="client.secret_renewed").latest("created_at")
    assert "previous_until" in event.metadata
    # Pasado el plazo solo vale el nuevo.
    Client.objects.filter(pk=client.pk).update(previous_secret_until=timezone.now())
    assert ask(client, first).status_code == 401
    assert ask(client, second).status_code == 200

    # Nunca más de dos, y el anterior se puede anular antes: arrastra lo emitido.
    third = renew_secret(owner, client, timedelta(hours=1))
    fourth = renew_secret(owner, client, timedelta(hours=1))
    assert [ask(client, s).status_code for s in (second, third, fourth)] == [401, 200, 200]
    value = token((client, third))
    forget_previous_secret(owner, client)
    assert notes.introspect(value).json() == INACTIVE
    assert [ask(client, s).status_code for s in (third, fourth)] == [401, 200]
    assert AuditEvent.objects.filter(action="client.previous_secret_ended").count() == 1

    # Si se ha filtrado, no queda ninguno de los de antes.
    renew_secret(owner, client, timedelta(hours=1))
    last = renew_secret(owner, client)
    assert [ask(client, s).status_code for s in (fourth, last)] == [401, 200]
    with pytest.raises(ValueError, match="24 horas"):
        renew_secret(owner, client, SECRET_OVERLAP + timedelta(seconds=1))


def test_a_web_application_keeps_working_with_either_secret(owner: User, notes: App) -> None:
    after = App(notes.client, renew_secret(owner, notes.client, SECRET_OVERLAP), notes.user)
    for app in (notes, after):
        tokens = app.tokens(resource=RESOURCE)
        assert app.introspect(tokens["access_token"]).json()["active"]
        assert app.refresh(tokens["refresh_token"]).status_code == 200
    # Una sesión empezada con el anterior sigue con el nuevo, después del plazo.
    tokens = notes.tokens(resource=RESOURCE)
    Client.objects.filter(pk=notes.client.pk).update(previous_secret_until=timezone.now())
    assert notes.introspect(tokens["access_token"]).status_code == 401
    assert notes.refresh(tokens["refresh_token"]).status_code == 401
    assert notes.token(notes.code()).status_code == 401
    assert after.introspect(tokens["access_token"]).json()["active"]
    assert after.refresh(tokens["refresh_token"]).status_code == 200


def test_the_previous_secret_does_not_open_a_disabled_client(
    owner: User, service: tuple[Client, str]
) -> None:
    client, first = service
    renew_secret(owner, client, SECRET_OVERLAP)
    set_client_enabled(owner, client, False)
    assert ask(client, first).status_code == 401


def test_disabling_it_ends_what_was_issued_for_good(
    owner: User, notes: App, service: tuple[Client, str]
) -> None:
    value = token(service)
    set_client_enabled(owner, service[0], False)
    assert notes.introspect(value).json() == INACTIVE
    assert ask(*service).status_code == 401
    set_client_enabled(owner, service[0], True)
    assert notes.introspect(value).json() == INACTIVE
    assert ask(*service).status_code == 200


def test_it_can_revoke_its_own_token(notes: App, service: tuple[Client, str]) -> None:
    value = token(service)
    notes.revoke(value)
    assert notes.introspect(value).json()["active"]
    assert App(service[0], service[1], notes.user).revoke(value).status_code == 200
    assert notes.introspect(value).json() == INACTIVE


def test_it_expires(owner: User, notes: App, service: tuple[Client, str]) -> None:
    machines.set_terms(owner, service[0], timezone.now() + timedelta(days=1), None)
    value = token(service)
    assert notes.introspect(value).json()["active"]
    Client.objects.filter(pk=service[0].pk).update(expires_at=timezone.now())
    assert notes.introspect(value).json() == INACTIVE
    assert ask(*service).status_code == 401
    with pytest.raises(ValidationError):
        machines.set_terms(owner, service[0], timezone.now() - timedelta(days=1), None)


def test_its_application_and_organization_count(
    owner: User, notes: App, service: tuple[Client, str], home: Organization
) -> None:
    application = notes.client.application
    value = token(service)
    set_active(owner, application, False)
    assert ask(*service).status_code == 401
    set_active(owner, application, True)
    assert notes.introspect(value).json()["active"]
    withdraw(owner, application, home)
    assert notes.introspect(value).json() == INACTIVE


def test_nothing_is_issued_after_the_change(owner: User, service: tuple[Client, str]) -> None:
    """La petición ya había comprobado el secreto cuando otro lo cambió."""

    class Asked:
        client = Client.objects.get(pk=service[0].pk)
        # Lo que oauthlib mira al construir el error.
        redirect_uri = client_id = scopes = response_type = response_mode = None
        grant_type = state = None

    with transaction.atomic():
        _still_the_same(Asked)
    # Renovar sin corte no estorba a quien ya estaba pidiendo.
    renew_secret(owner, service[0], SECRET_OVERLAP)
    with transaction.atomic():
        _still_the_same(Asked)
    renew_secret(owner, service[0])
    with pytest.raises(Exception, match="invalid_client"), transaction.atomic():
        _still_the_same(Asked)


# Roles


def test_its_roles_are_the_ones_given(
    owner: User, person: User, notes: App, service: tuple[Client, str], home: Organization
) -> None:
    application = notes.client.application
    reader = roles.define(owner, application, "lector", "Lector")
    roles.define(owner, application, "editor", "Editor")
    value = token(service)
    machines.grant_role(owner, service[0], reader)
    assert notes.introspect(value).json()["roles"] == ["lector"]
    with pytest.raises(people.AlreadyAssignedError):
        machines.grant_role(owner, service[0], reader)

    # Quien gestiona aplicaciones, pero no concede roles, tampoco los da aquí.
    people.assign_role(owner, person, "org.admin", home)
    with pytest.raises(PermissionDenied):
        machines.revoke_role(person, service[0], reader)

    machines.revoke_role(owner, service[0], reader)
    assert notes.introspect(value).json()["roles"] == []
    with pytest.raises(people.NotAssignedError):
        machines.revoke_role(owner, service[0], reader)
    found = AuditEvent.objects.filter(action__startswith="client.role_").order_by("created_at")
    assert [(e.action, e.metadata["role"]) for e in found] == [
        ("client.role_granted", "lector"),
        ("client.role_revoked", "lector"),
    ]


def test_roles_of_another_application_do_not_fit(
    owner: User, notes: App, service: tuple[Client, str], home: Organization
) -> None:
    foreign = roles.define(owner, register(owner, home, "otra", "Otra"), "admin", "Admin")
    with pytest.raises(ValueError, match="misma aplicación"):
        machines.grant_role(owner, service[0], foreign)
    own = roles.define(owner, notes.client.application, "admin", "Admin")
    with pytest.raises(ValueError, match="misma aplicación"):
        machines.grant_role(owner, notes.client, own)


# Registro


def test_what_each_kind_needs(owner: User, person: User, notes: App, home: Organization) -> None:
    application = notes.client.application
    soon = timezone.now() + timedelta(days=30)
    stranger = User.objects.create_user("zoe@x.org", status=User.Status.ACTIVE)
    agent, service, web = ClientKind.AGENT, ClientKind.SERVICE, ClientKind.WEB
    cases: list[tuple[ClientKind, dict[str, Any], str]] = [
        (agent, {}, "expires_at"),
        (agent, {"expires_at": soon}, "responsible"),
        (agent, {"responsible": person}, "expires_at"),
        (agent, {"expires_at": soon, "responsible": stranger}, "responsible"),
        (agent, {"expires_at": soon + timedelta(days=365), "responsible": person}, "expires_at"),
        (service, {"responsible": person}, "responsible"),
        (service, {"expires_at": timezone.now()}, "expires_at"),
        (web, {"expires_at": soon}, "expires_at"),
    ]
    for kind, terms, field in cases:
        with pytest.raises(ValidationError) as error:
            add_client(owner, application, "X", kind, [], **terms)
        assert field in error.value.message_dict, (kind, terms)
    with pytest.raises(ValidationError, match="retornos"):
        add_client(owner, application, "X", service, ["https://x.org/"])
    with pytest.raises(ValidationError, match="no tiene API"):
        add_client(owner, register(owner, home, "sin", "Sin"), "X", service, [])


def test_the_database_refuses_an_agent_without_responsible(agent: tuple[Client, str]) -> None:
    row = Client.objects.filter(pk=agent[0].pk)
    for change in ({"responsible": None}, {"expires_at": None}, {"kind": "service"}):
        with pytest.raises(IntegrityError), transaction.atomic():
            row.update(**change)


# Agentes


def test_an_agent_has_its_own_identity(notes: App, agent: tuple[Client, str]) -> None:
    answer = notes.introspect(token(agent)).json()
    assert (answer["subject_type"], answer["sub"]) == ("agent", agent[0].client_id)


@pytest.mark.parametrize("how", ["suspended", "deleted", "membership", "removed", "leaves"])
def test_without_its_responsible_an_agent_stops(
    owner: User,
    person: User,
    notes: App,
    agent: tuple[Client, str],
    service: tuple[Client, str],
    home: Organization,
    how: str,
) -> None:
    value, other = token(agent), token(service)
    {
        "suspended": lambda: people.suspend(owner, person),
        "deleted": lambda: people.delete(owner, person),
        "membership": lambda: registry.set_member_status(owner, home, person, active=False),
        "removed": lambda: registry.remove_member(owner, home, person),
        "leaves": lambda: people.delete_own(person),
    }[how]()

    assert notes.introspect(value).json() == INACTIVE
    assert ask(*agent).status_code == 401
    assert notes.introspect(other).json()["active"]
    row = Client.objects.get(pk=agent[0].pk)
    assert not row.enabled
    assert (row.responsible is None) is (how in {"deleted", "leaves"})
    event = AuditEvent.objects.get(action="client.disabled")
    assert (event.actor_type, event.metadata["reason"]) == ("system", "responsible")
    # Sin responsable válido no se puede activar otra vez.
    with pytest.raises(ValidationError):
        set_client_enabled(owner, row, True)


def test_it_stays_suspended_until_someone_answers_for_it(
    owner: User, person: User, notes: App, agent: tuple[Client, str]
) -> None:
    value = token(agent)
    people.suspend(owner, person)
    people.reactivate(owner, person)
    assert ask(*agent).status_code == 401

    machines.set_terms(owner, agent[0], timezone.now() + timedelta(days=9), owner)
    assert ask(*agent).status_code == 401
    set_client_enabled(owner, agent[0], True)
    assert ask(*agent).status_code == 200
    assert notes.introspect(value).json() == INACTIVE
    event = AuditEvent.objects.get(action="client.terms_changed")
    assert event.metadata["responsible"] == str(owner.pk)


def test_another_organization_leaving_does_not_matter(
    owner: User, person: User, agent: tuple[Client, str]
) -> None:
    acme = registry.create(owner, "Acme", "acme")
    registry.add_member(owner, acme, person.email)
    registry.remove_member(owner, acme, person)
    assert ask(*agent).status_code == 200


def test_the_person_sees_which_agents_they_answer_for(
    person: User, agent: tuple[Client, str]
) -> None:
    (found,) = export(person)["agents"]
    assert (found["name"], found["application"], found["active"]) == ("Asistente", "Notas", True)


# Consola


def test_the_console_creates_and_runs_an_agent(
    owner: User, owner_client: Http, person: User, notes: App
) -> None:
    application = notes.client.application
    roles.define(owner, application, "lector", "Lector")
    base = f"/console/applications/{application.pk}/clients/"
    until = (timezone.now() + timedelta(days=30)).date().isoformat()
    form = {"name": "Asistente", "kind": "agent", "until": until, "responsible": "nadie@x.org"}
    page = owner_client.post(f"{base}new/", form)
    assert "miembro activo" in page.content.decode()
    page = owner_client.post(f"{base}new/", form | {"responsible": person.email})
    assert page.context["secret"]
    client = Client.objects.get(kind="agent")
    url = f"{base}{client.pk}/"

    text = owner_client.get(url).content.decode()
    assert person.email in text
    assert until in text
    assert "Retornos" not in text
    owner_client.post(f"{url}roles/", {"role": "lector", "give": "1"})
    assert machines.role_codes(client) == ["lector"]
    owner_client.post(f"{url}roles/", {"role": "lector"})
    assert not ClientRole.objects.exists()
    owner_client.post(f"{url}roles/", {"role": "nada", "give": "1"})
    assert not ClientRole.objects.exists()

    page = owner_client.post(f"{url}terms/", {"until": "", "responsible": person.email})
    assert "siempre caduca" in page.content.decode()
    later = (timezone.now() + timedelta(days=60)).date()
    owner_client.post(f"{url}terms/", {"until": str(later), "responsible": owner.email})
    client.refresh_from_db()
    assert client.responsible == owner
    assert client.expires_at is not None
    assert client.expires_at.date() == later + timedelta(days=1)

    people.assign_role(owner, person, "org.owner", application.organization)
    machines.set_terms(owner, client, client.expires_at, person)
    people.suspend(owner, person)
    page = owner_client.post(f"{url}enabled/", {"enabled": "1"}, follow=True)
    assert "miembro activo" in page.content.decode()


def test_the_console_only_treats_machines_as_such(owner_client: Http, notes: App) -> None:
    base = f"/console/applications/{notes.client.application.pk}/clients/{notes.client.pk}/"
    for name in ("terms/", "roles/"):
        assert owner_client.post(base + name, {"role": "x"}).status_code == 404


def test_another_organization_does_not_reach_it(
    owner: User, person: User, agent: tuple[Client, str]
) -> None:
    acme = registry.create(owner, "Acme", "acme")
    registry.add_member(owner, acme, person.email)
    people.assign_role(owner, person, "org.owner", acme)
    with pytest.raises(PermissionDenied):
        machines.set_terms(person, agent[0], timezone.now() + timedelta(days=9), person)
    with pytest.raises(PermissionDenied):
        renew_secret(person, agent[0])


# Manifiesto

MANIFEST = """
code = "notas"
name = "Notas"
resource = "https://api.notas.example.org/"

[[roles]]
code = "lector"
name = "Lector"

[[clients]]
name = "tareas"
kind = "service"
roles = ["lector"]
secret_file = "tareas.secret"

[[clients]]
name = "asistente"
kind = "agent"
expires = {until}
responsible = "{email}"
secret_file = "asistente.secret"
"""


def test_the_manifest_declares_them(
    owner: User, person: User, home: Organization, tmp_path: Path
) -> None:
    Membership.objects.create(user=person, organization=home, status="active")
    until = (timezone.now() + timedelta(days=30)).date()
    text = MANIFEST.format(until=until, email=person.email)
    path = tmp_path / "notas.toml"

    def run(content: str) -> list[str]:
        path.write_text(content, encoding="utf-8")
        out = StringIO()
        call_command("register_application", str(path), stdout=out)
        return out.getvalue().splitlines()

    assert "Cliente tareas: rol lector dado." in run(text)
    tareas = Client.objects.get(name="tareas")
    secret = (tmp_path / "tareas.secret").read_text(encoding="utf-8").strip()
    assert ask(tareas, secret).status_code == 200
    assert Client.objects.get(name="asistente").responsible == person
    assert run(text)[0] == "Sin cambios."

    later = text.replace(str(until), str(until + timedelta(days=1)))
    assert run(later)[0] == "Cliente asistente: caducidad o responsable cambiados."
    assert (
        run(later.replace('roles = ["lector"]\n', ""))[0] == "Cliente tareas: rol lector retirado."
    )
    for change, message in [
        ((f"expires = {until}", ""), "siempre caduca"),
        ((f"expires = {until}", f'expires = "{until}"'), "sin comillas"),
        ((f'responsible = "{person.email}"', ""), "responsible"),
        ((person.email, "nadie@x.org"), "miembro activo"),
        (('roles = ["lector"]', 'roles = ["nada"]'), "no tiene: nada"),
        (('kind = "service"', 'kind = "api"'), "expires y roles"),
    ]:
        with pytest.raises(CommandError, match=message):
            run(text.replace(*change))
