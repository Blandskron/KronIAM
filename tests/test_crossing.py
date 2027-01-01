"""Batería de aislamiento (T5-06): todo lo de una organización, intentado desde otra.

Quien administra Beta prueba cada ruta y cada operación con lo de Alfa, también mezclando su
propia organización en la ruta con objetos de Alfa. Nada responde con datos y nada cambia.
"""

import json
import re
import time
from collections.abc import Iterator
from dataclasses import dataclass, replace
from datetime import timedelta
from typing import Any

import pytest
from allauth.mfa.models import Authenticator
from allauth.socialaccount.models import SocialAccount
from conftest import PASSWORD
from django.apps import apps
from django.test import Client as Http
from django.utils import timezone
from oauth2_provider.settings import oauth2_settings
from pytest_django import Settings
from relying import CALLBACK, ISSUER, App, ask_as
from test_contract import ENDPOINTS, OPERATIONS, OWNER

from accounts.models import User, UserSession
from accounts.sessions import AUTHENTICATED_AT
from applications import permissions as app_permissions
from applications import roles as app_roles
from applications.administration import set_permissions
from applications.models import Application, ApplicationRoleAssignment, DefinedPermission
from applications.models import Client as OAuthClient
from applications.services import (
    ClientKind,
    add_client,
    grant_permission,
    register,
    renew_secret,
)
from audit.services import CLI
from authorization import groups
from authorization import organizations as registry
from authorization.catalog import Permission
from authorization.models import Group, RoleAssignment
from authorization.people import assign_role
from capabilities import services as capabilities
from capabilities.catalog import CATALOG, INVITATIONS
from core.access import PUBLIC, SESSION
from invitations import services as invitations
from oidc.models import Consent
from organizations.models import Invitation, Organization, OrganizationManager

pytestmark = pytest.mark.django_db
API = "https://api.alfa.example.org/"


@dataclass
class Side:
    organization: Organization
    admin: User
    member: User
    application: Application
    client: OAuthClient
    secret: str
    group: Group
    assignment: RoleAssignment
    grant: ApplicationRoleAssignment
    group_grant: Any
    invitation: Invitation
    # Un agente que administra su organización con todo lo que se le puede dar.
    agent: OAuthClient
    agent_secret: str


@pytest.fixture(autouse=True)
def issuer(settings: Settings) -> Iterator[None]:
    settings.KRONIAM = replace(settings.KRONIAM, public_url=ISSUER)
    oauth2_settings.reload()
    yield
    oauth2_settings.reload()


def _person(owner: User, organization: Organization, email: str) -> User:
    person, _, _ = registry.add_member(owner, organization, email, email.split("@")[0])
    person.set_password(PASSWORD)
    person.status = User.Status.ACTIVE
    person.save()
    return person


def _side(owner: User, slug: str) -> Side:
    organization = registry.create(owner, slug.title(), slug)
    admin = _person(owner, organization, f"admin@{slug}.org")
    assign_role(owner, admin, "org.owner", organization)
    member = _person(owner, organization, f"ana@{slug}.org")
    assign_role(owner, member, "org.admin", organization)
    application = register(owner, organization, f"notas-{slug}", f"Notas {slug}", API + slug)
    client, secret = add_client(owner, application, "Web", ClientKind.WEB, [CALLBACK])
    add_client(owner, application, "Servicio", ClientKind.API, [])
    group = groups.create(owner, organization, "Equipo")
    groups.add_member(owner, group, member)
    editor = app_roles.define(owner, application, "editor", "Editor")
    app_permissions.define(owner, application, "notas:leer", "Leer")
    app_permissions.assign(owner, editor, ["notas:leer"])
    grant = app_roles.grant(owner, editor, member, organization)
    app_roles.grant_to_group(owner, editor, group)
    grant_permission(owner, organization, application, Permission.MEMBERS_READ)
    invitations.invite(owner, organization, f"luis@{slug}.org")
    agent, agent_secret = add_client(
        *(owner, application, "Altas", ClientKind.AGENT, []),
        expires_at=timezone.now() + timedelta(days=1),
        responsible=member,
        manages_kroniam=True,
    )
    set_permissions(
        owner, organization, agent, [Permission.MEMBERS_MANAGE, Permission.APPLICATIONS_MANAGE]
    )
    return Side(
        organization,
        admin,
        member,
        application,
        client,
        secret,
        group,
        RoleAssignment.objects.in_organization(organization).get(user=member),
        grant,
        app_roles.group_grants(owner, application, organization)[0],
        Invitation.objects.in_organization(organization).get(),
        agent,
        agent_secret,
    )


@pytest.fixture
def sides(owner: User) -> tuple[Side, Side]:
    capabilities.add(CATALOG[INVITATIONS], CLI)
    capabilities.activate(CATALOG[INVITATIONS], CLI)
    return _side(owner, "alfa"), _side(owner, "beta")


def snapshot() -> dict[str, list[str]]:
    """Todas las filas de identidad, acceso y aplicaciones, para ver que nada cambió."""
    found = {}
    identity = ("accounts", "mfa", "socialaccount")
    for label in (*identity, "organizations", "authorization", "applications", "oidc"):
        for model in apps.get_app_config(label).get_models():
            manager = model._default_manager
            rows = (
                manager.across_organizations()
                if isinstance(manager, OrganizationManager)
                else model._base_manager.all()
            )
            found[model.__name__] = sorted(map(repr, rows.values()))
    return found


def admin_of(side: Side) -> Http:
    http = Http()
    http.force_login(side.admin)
    session = http.session
    session[AUTHENTICATED_AT] = int(time.time())
    session.save()
    return http


def values(
    alfa: Side, organization: Organization, route: str, session: str, consent: str
) -> dict[str, str]:
    client = alfa.agent if "/machines/" in route else alfa.client
    return {
        "uuid:organization_id": str(organization.pk),
        "uuid:other_id": str(alfa.organization.pk),
        "uuid:application_id": str(alfa.application.pk),
        "int:client_id": str(client.pk),
        "uuid:person_id": str(alfa.member.pk),
        "uuid:assignment_id": str(alfa.assignment.pk),
        "uuid:group_id": str(alfa.group.pk),
        "uuid:grant_id": str(alfa.group_grant.pk),
        "uuid:role_id": str(alfa.grant.role_id),
        "uuid:permission_id": str(DefinedPermission.objects.get(application=alfa.application).pk),
        "uuid:invitation_id": str(alfa.invitation.pk),
        "uuid:event_id": "00000000-0000-0000-0000-000000000000",
        "uuid:session_id": session,
        "uuid:consent_id": consent,
        "str:code": "editor",
        "str:role": "editor",
        "str:permission": "notas:leer",
        "slug:capability": "email",
        "slug:code": "email",
        "slug:provider": "google",
        "int:passkey": str(Authenticator.objects.get(user=alfa.member).pk),
        "str:token": "x",
        "str:key": "x",
    }


DATA = {
    "active": "0",
    "allow": "0",
    "choice": "ana@alfa.org",
    "email": "eva@beta.org",
    "display_name": "Eva",
    "role": "editor",
    "code": "otro",
    "name": "Cambio",
    "redirect_uris": "https://beta.example.org/cb",
    "kind": "web",
    "organization": "",
}
ROUTES = [
    (route, kind)
    for route, kind in ENDPOINTS
    if kind != OWNER and "<" in route and not route.startswith("/recover/")
]
# El cuerpo con el que cada operación llegaría a hacer algo, por el final de su ruta.
BODIES: dict[str, dict[str, Any]] = {
    "policies": {"requires_second_factor": False, "max_login_age": None},
    "members": {"email": "eva@beta.org"},
    "invitations": {"email": "eva@beta.org"},
    "groups": {"name": "Otro"},
    "applications": {"code": "otra", "name": "Otra"},
    "permissions": {"code": "notas:leer", "name": "Leer"},
    "roles": {"code": "otro", "name": "Otro"},
    "clients": {"name": "Otro", "kind": "api"},
}


def tried_with(alfa: Side, beta: Side, route: str, session: str, consent: str) -> Iterator[str]:
    """La ruta con la organización de Alfa y, mezclando, con la propia de Beta."""
    for organization in (alfa.organization, beta.organization):
        names = set(re.findall(r"<([^>]+)>", route))
        if organization == beta.organization and names <= {"uuid:organization_id"}:
            continue  # Solo lo de Beta: es suya.
        url = route
        for name, value in values(alfa, organization, route, session, consent).items():
            url = url.replace(f"<{name}>", value)
        assert "<" not in url, url
        yield url


def test_the_other_organization_reaches_nothing(sides: tuple[Side, Side]) -> None:
    alfa, beta = sides
    login = Http()
    assert login.post("/login/", {"email": alfa.member.email, "password": PASSWORD}).status_code
    session = str(UserSession.objects.get(user=alfa.member).pk)
    consent = str(Consent.objects.create(user=alfa.member, client=alfa.client, scope="openid").pk)
    Authenticator.objects.create(user=alfa.member, type="webauthn", data={"name": "Portátil"})
    SocialAccount.objects.create(user=alfa.member, provider="google", uid="1", extra_data={})
    http = admin_of(beta)
    before = snapshot()
    tried = 0

    for route, kind in ROUTES:
        for url in tried_with(alfa, beta, route, session, consent):
            for method in ("get", "post"):
                response = getattr(http, method)(url, DATA if method == "post" else None)
                tried += 1
                # Lo de la propia cuenta vuelve a ella sin hacer nada con lo ajeno.
                if kind == SESSION and response.status_code == 302:
                    assert response["Location"] == "/account/", url
                    continue
                # El paso de salida es de cada sesión: una clave ajena lleva al inicio.
                if route.startswith("/leave/") and response.status_code == 302:
                    assert response["Location"] == "/", url
                    continue
                # La vuelta de un proveedor que este navegador no empezó.
                if route.endswith("/callback/") and response.status_code == 400:
                    continue
                assert response.status_code in {401, 403, 404, 405}, (method, url)
    assert tried > 120
    tried = 0
    for route, method, rule in OPERATIONS:
        if "<" not in route:
            continue
        for url in tried_with(alfa, beta, route, session, consent):
            sent = json.dumps(BODIES.get(url.rstrip("/").rsplit("/", 1)[1], {}))
            data = {} if method == "get" else {"data": sent, "content_type": "application/json"}
            response = getattr(http, method)(url, **data)
            tried += 1
            # Cerrar una sesión o retirar un permiso ajenos responde igual que si ya no
            # estuvieran: no dice que existen, y abajo se ve que siguen.
            quiet = {204} if rule.access == SESSION else set()
            # Entrar con un proveedor no pasa de aquí: ya hay una sesión, que es la suya.
            if rule.access == PUBLIC and response.status_code == 409:
                continue
            # 404 si no la ve; 403, que no dice nada de Alfa, en lo que es de la plataforma.
            allowed = {404} if rule.within else {403, 404} | quiet
            assert response.status_code in allowed, (method, url, response.content)
    assert tried > 120
    assert snapshot() == before
    # Ana sigue con su sesión.
    assert login.get("/account/").status_code == 200


def test_the_agent_of_the_other_organization_reaches_nothing(sides: tuple[Side, Side]) -> None:
    """Lo mismo, con el token de un agente que en la suya lo puede todo (ADR-32)."""
    alfa, beta = sides
    nobody = "00000000-0000-0000-0000-000000000000"
    Authenticator.objects.create(user=alfa.member, type="webauthn", data={"name": "Portátil"})
    token = ask_as(beta.agent, beta.agent_secret).json()["access_token"]
    headers = {"Authorization": f"Bearer {token}"}
    own = Http().get(f"/api/v1/organizations/{beta.organization.pk}/groups/", headers=headers)
    assert own.status_code == 200
    before, tried = snapshot(), 0
    for route, method, rule in OPERATIONS:
        if "<" not in route or rule.access == PUBLIC:
            continue
        for url in tried_with(alfa, beta, route, nobody, nobody):
            sent = json.dumps(BODIES.get(url.rstrip("/").rsplit("/", 1)[1], {}))
            data = {} if method == "get" else {"data": sent, "content_type": "application/json"}
            response = getattr(Http(), method)(url, headers=headers, **data)
            tried += 1
            # Lo que nunca puede un agente se le dice sin mirar de quién es.
            allowed = {404} if rule.machines else {403, 404}
            assert response.status_code in allowed, (method, url, response.content)
    assert tried > 100
    assert snapshot() == before


def test_what_is_yours_does_not_take_what_is_not(sides: tuple[Side, Side]) -> None:
    """Con la organización, la aplicación y el grupo propios, y una sola cosa de Alfa."""
    alfa, beta = sides
    http = admin_of(beta)
    base = f"/api/v1/organizations/{beta.organization.pk}/"
    app = f"{base}applications/{beta.application.pk}/"
    responsible = {"responsible_id": str(alfa.member.pk), "expires_at": "2099-01-01T00:00:00Z"}
    before = snapshot()

    for method, path, body, status in (
        ("put", f"{base}groups/{beta.group.pk}/members/{alfa.member.pk}/", {}, 404),
        ("delete", f"{base}groups/{beta.group.pk}/members/{alfa.member.pk}/", {}, 404),
        ("put", f"{app}people/{alfa.member.pk}/roles/editor/", {}, 404),
        ("delete", f"{app}people/{alfa.member.pk}/roles/editor/", {}, 404),
        ("put", f"{app}groups/{alfa.group.pk}/roles/editor/", {}, 404),
        ("delete", f"{app}groups/{alfa.group.pk}/roles/editor/", {}, 404),
        ("put", f"{app}organizations/{alfa.organization.pk}/", {}, 404),
        ("delete", f"{app}organizations/{alfa.organization.pk}/", {}, 404),
        ("get", f"{app}clients/{alfa.client.pk}/", {}, 404),
        ("patch", f"{app}clients/{alfa.client.pk}/", {"redirect_uris": [CALLBACK]}, 404),
        ("post", f"{app}clients/{alfa.client.pk}/secret/", {}, 404),
        ("post", f"{app}clients/{alfa.client.pk}/disable/", {}, 404),
        ("put", f"{app}clients/{alfa.client.pk}/roles/editor/", {}, 404),
        ("put", f"{base}machines/{alfa.agent.pk}/permissions/", {"permissions": []}, 404),
        # Quien no es miembro no responde de un agente, y no se dice que tiene cuenta.
        ("post", f"{app}clients/", {"name": "X", "kind": "agent"} | responsible, 400),
    ):
        data = {"data": json.dumps(body), "content_type": "application/json"}
        response = getattr(http, method)(path, **({} if method == "get" else data))
        assert response.status_code == status, (method, path, response.content)
    assert response.json()["fields"] == {"responsible_id": ["No es miembro de la organización."]}
    assert snapshot() == before


def test_the_selector_does_not_open_another_organization(sides: tuple[Side, Side]) -> None:
    alfa, beta = sides
    http = admin_of(beta)

    http.post("/console/organization/", {"organization": str(alfa.organization.pk)})

    listing = http.get("/console/applications/").content.decode()
    assert beta.application.name in listing
    assert alfa.application.name not in listing
    page = http.get("/console/organizations/").content.decode()
    assert alfa.organization.name not in page


def test_tokens_do_not_cross(owner: User, sides: tuple[Side, Side]) -> None:
    alfa, beta = sides
    app = App(alfa.client, alfa.secret, alfa.member)
    resource = alfa.application.resource
    token = app.token(app.code(resource=resource)).json()["access_token"]
    assert app.introspect(token).json()["organization"] == str(alfa.organization.pk)

    # La aplicación de Beta no lo puede consultar: no es su audiencia.
    theirs = App(beta.client, beta.secret, beta.member)
    assert theirs.introspect(token).json() == {"active": False}
    # El servicio de Beta no lee el directorio de Alfa, aunque Beta le dio el suyo.
    service = OAuthClient.objects.get(application=beta.application, kind=ClientKind.API)
    asked = {
        "grant_type": "client_credentials",
        "client_id": service.client_id,
        "client_secret": renew_secret(owner, service),
    }
    value = Http().post("/oauth/token", asked).json()
    headers = {"Authorization": f"Bearer {value['access_token']}"}
    own = Http().get(f"/api/v1/organizations/{beta.organization.pk}/members/", headers=headers)
    assert own.status_code == 200
    other = Http().get(f"/api/v1/organizations/{alfa.organization.pk}/members/", headers=headers)
    assert other.status_code == 404
