"""Batería de aislamiento (T5-06): todo lo de una organización, intentado desde otra.

Quien administra Beta prueba cada ruta con lo de Alfa, también mezclando su propia
organización en la ruta con objetos de Alfa. Nada responde con datos y nada cambia.
"""

import re
import time
from collections.abc import Iterator
from dataclasses import dataclass, replace
from typing import Any

import pytest
from allauth.mfa.models import Authenticator
from allauth.socialaccount.models import SocialAccount
from conftest import PASSWORD
from django.apps import apps
from django.test import Client as Http
from oauth2_provider.settings import oauth2_settings
from pytest_django import Settings
from relying import CALLBACK, ISSUER, App
from test_contract import ENDPOINTS, OWNER

from accounts.models import User, UserSession
from accounts.sessions import AUTHENTICATED_AT
from applications import roles as app_roles
from applications.models import Application, ApplicationRoleAssignment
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
from core.access import SESSION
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
    grant = app_roles.grant(owner, editor, member, organization)
    app_roles.grant_to_group(owner, editor, group)
    grant_permission(owner, organization, application, Permission.MEMBERS_READ)
    invitations.invite(owner, organization, f"luis@{slug}.org")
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


def values(alfa: Side, organization: Organization, session: str, consent: str) -> dict[str, str]:
    return {
        "uuid:organization_id": str(organization.pk),
        "uuid:application_id": str(alfa.application.pk),
        "int:client_id": str(alfa.client.pk),
        "uuid:person_id": str(alfa.member.pk),
        "uuid:assignment_id": str(alfa.assignment.pk),
        "uuid:group_id": str(alfa.group.pk),
        "uuid:grant_id": str(alfa.group_grant.pk),
        "uuid:invitation_id": str(alfa.invitation.pk),
        "uuid:event_id": "00000000-0000-0000-0000-000000000000",
        "uuid:session_id": session,
        "uuid:consent_id": consent,
        "str:code": "editor",
        "slug:capability": "email",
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
        # Con la organización de Alfa y, mezclando, con la propia de Beta.
        for organization in {alfa.organization, beta.organization}:
            names = set(re.findall(r"<([^>]+)>", route))
            if organization == beta.organization and names <= {"uuid:organization_id"}:
                continue  # Solo lo de Beta: es suya.
            url = route
            for name, value in values(alfa, organization, session, consent).items():
                url = url.replace(f"<{name}>", value)
            assert "<" not in url, url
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
    assert tried > 150
    assert snapshot() == before
    # Ana sigue con su sesión.
    assert login.get("/account/").status_code == 200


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
