"""Contrato de acceso: cada ruta y cada operación está clasificada y se comporta como declara."""

from collections.abc import Iterator
from dataclasses import replace
from typing import Any

import pytest
from django.http import HttpRequest, HttpResponse
from django.test import Client
from django.urls import URLPattern, URLResolver, get_resolver, path
from pytest_django import Settings

from accounts.models import User
from api.rules import Rule
from applications.models import (
    Application,
    ApplicationAccess,
    ApplicationRole,
    DefinedPermission,
)
from applications.models import Client as OAuthClient
from audit.models import AuditEvent
from audit.services import CLI
from authorization.catalog import SYSTEM_ROLES, Permission
from authorization.models import Group, RoleAssignment, Scope
from authorization.services import system_role
from capabilities import services as capabilities
from capabilities.catalog import CATALOG, INVITATIONS
from capabilities.email import EMAIL
from console.admin import site
from console.organizations import SESSION_KEY
from core.access import MACHINE, PUBLIC, SESSION
from organizations.models import Membership, Organization

# Django Admin: solo propietarios. Sus vistas las protege ``DiagnosticSite``.
OWNER = "owner"
# Valor de ejemplo de cada parámetro de ruta.
PERSON = "5e2b6b39-0a53-4b52-a7a5-0d4b0b1f0a01"
SAMPLES = {
    "str:token": "x",
    "str:key": "x",
    "uuid:person_id": PERSON,
    "uuid:assignment_id": PERSON,
    "uuid:session_id": PERSON,
    "uuid:event_id": PERSON,
    "uuid:consent_id": PERSON,
    "uuid:application_id": PERSON,
    "int:client_id": "1",
    "uuid:organization_id": PERSON,
    "uuid:other_id": PERSON,
    "uuid:group_id": PERSON,
    "uuid:grant_id": PERSON,
    "uuid:role_id": PERSON,
    "uuid:permission_id": PERSON,
    "uuid:invitation_id": PERSON,
    "str:code": "org.admin",
    "str:role": "org.admin",
    "str:permission": "notas:leer",
    "slug:capability": "email",
    "slug:code": "email",
    "slug:provider": "x",
    "int:passkey": "1",
}


def endpoints(patterns: list[Any], prefix: str = "/") -> Iterator[tuple[str, Any]]:
    for pattern in patterns:
        route = prefix + str(pattern.pattern)
        if isinstance(pattern, URLResolver):
            yield from endpoints(pattern.url_patterns, route)
        else:
            yield route, pattern


def access(pattern: URLPattern) -> str | None:
    declared: str | None = getattr(pattern.callback, "access", None)
    # Las vistas de un modelo guardan su ``ModelAdmin``; las demás, el sitio.
    owner = getattr(pattern.callback, "model_admin", pattern.callback)
    if declared is None and getattr(owner, "admin_site", None) is site:
        return OWNER
    return declared


def address(route: str) -> str:
    for name, value in SAMPLES.items():
        route = route.replace(f"<{name}>", value)
    assert "<" not in route, f"Falta un valor de ejemplo en SAMPLES para {route}"
    return route


# Las rutas de la API llevan una declaración por método; las demás, una sola.
OPERATIONS: list[tuple[str, str, Rule]] = []
ENDPOINTS: list[tuple[str, str | None]] = []
for route, found in endpoints(get_resolver().url_patterns):
    rules = getattr(found.callback, "rules", None)
    if rules is None:
        ENDPOINTS.append((route, access(found)))
    else:
        OPERATIONS += [(route, method, rule) for method, rule in rules.items()]
OWN = [(address(route), kind) for route, kind in ENDPOINTS if kind != OWNER]


def test_every_endpoint_is_classified() -> None:
    known = {PUBLIC, SESSION, *Permission}

    assert [route for route, kind in ENDPOINTS if kind not in {OWNER, *known}] == []
    assert len(OWN) > 10
    # Con el token de un servicio o un agente y sin que nadie le dé nada, solo saber quién es.
    others = {(route, rule.access) for route, _, rule in OPERATIONS if rule.access not in known}
    assert others == {("/api/v1/machine/", MACHINE)}
    assert len(OPERATIONS) > 100
    # Todo lo de la API pasa por ahí, menos su documentación.
    documentation = {"/api/docs/", "/api/redoc/", "/api/v1/openapi.json"}
    assert {route for route, _ in ENDPOINTS if route.startswith("/api/")} == documentation


def test_an_unclassified_endpoint_is_detected() -> None:
    def view(request: HttpRequest) -> HttpResponse:
        return HttpResponse()

    ((_, pattern),) = endpoints([path("x/", view)])
    assert access(pattern) is None


def test_public_endpoints_are_the_expected_ones() -> None:
    """Abrir una ruta al público se decide aquí."""
    assert {url for url, kind in OWN if kind == PUBLIC} == {
        *("/", "/health/live", "/health/ready", "/theme/", "/setup/", "/leave/x/"),
        # El mismo esquema en todas las instalaciones; los datos siguen pidiendo sesión.
        *("/api/docs/", "/api/redoc/", "/api/v1/openapi.json"),
        *("/login/", "/logout/", "/recover/x/", "/django-admin/login/"),
        *("/recover/", "/signup/", "/signup/x/", "/login/code/", "/login/code/enter/"),
        *("/login/second-factor/", "/login/with/x/", "/login/with/x/callback/", "/login/passkey/"),
        "/invitation/x/",
        *("/.well-known/openid-configuration", "/.well-known/oauth-authorization-server"),
        "/.well-known/oauth-protected-resource/api/v1/",
        *("/oauth/authorize", "/oauth/token", "/oauth/userinfo", "/oauth/jwks.json"),
        *("/oauth/revoke", "/oauth/introspect", "/oauth/logout"),
    }
    entering = "/api/v1/auth/"
    assert {route.removeprefix(entering) for route, _, rule in OPERATIONS if public(rule)} == {
        *("", "login/", "second-factor/", "passkey/options/", "passkey/", "logout/"),
        *("code/", "code/finish/", "signup/", "signup/finish/", "recovery/", "password/"),
        *("invitation/", "invitation/signup/", "providers/<slug:provider>/"),
    }


def public(rule: Rule) -> bool:
    return rule.access == PUBLIC


@pytest.mark.parametrize(("url", "kind"), OWN)
def test_endpoint_without_session(client: Client, owner: User, url: str, kind: str) -> None:
    response = client.get(url)

    # La de Django Admin es pública y lleva a la página de acceso con su propio destino.
    asked_to_log_in = response.headers.get("Location") == f"/login/?next={url}"
    assert asked_to_log_in is (kind != PUBLIC)
    if kind not in {PUBLIC, SESSION}:
        assert client.post(url)["Location"] == "/login/?next=/"


def call(client: Client, method: str, route: str) -> Any:
    """Sin cuerpo que valga: quien no puede no llega a que se lo miren."""
    return getattr(client, method)(address(route), content_type="application/json")


def test_operations_without_session(client: Client, owner: User) -> None:
    for route, method, rule in OPERATIONS:
        if not public(rule):
            response = call(client, method, route)
            assert response.status_code == 401, (method, route)
            assert response.json()["code"] == "not_authenticated"


@pytest.mark.parametrize("role", [None, *SYSTEM_ROLES])
def test_endpoints_with_each_role(
    client: Client, person: User, settings: Settings, role: str | None
) -> None:
    permissions: frozenset[Permission] = frozenset()
    # Un rol de organización no abre ninguna ruta de plataforma.
    if role and SYSTEM_ROLES[role].scope == Scope.PLATFORM:
        permissions = SYSTEM_ROLES[role].permissions
        RoleAssignment.objects.create(user=person, role=system_role(role))
    User.objects.create_user("ficha@x.org", id=PERSON)
    AuditEvent.objects.create(id=PERSON, action="x.y", outcome="success", actor_type="cli")
    other = Organization.objects.create(id=PERSON, name="Otra", slug="otra")
    Membership.objects.create(organization=other, user_id=PERSON, status="active")
    Group.objects.create(id=PERSON, organization=other, name="Grupo")
    sample = Application.objects.create(id=PERSON, organization=other, code="c", name="C")
    ApplicationAccess.objects.create(application=sample, organization=other)
    OAuthClient.objects.create(
        id=1,
        application=sample,
        kind=OAuthClient.Kind.SERVICE,
        client_type=OAuthClient.CLIENT_CONFIDENTIAL,
        authorization_grant_type=OAuthClient.GRANT_AUTHORIZATION_CODE,
        algorithm=OAuthClient.RS256_ALGORITHM,
        manages_kroniam=True,
    )
    ApplicationRole.objects.create(id=PERSON, application=sample, code="r", name="R")
    DefinedPermission.objects.create(id=PERSON, application=sample, code="c:leer", name="Leer")
    capabilities.add(EMAIL, CLI)
    settings.KRONIAM = replace(settings.KRONIAM, public_url="http://testserver")
    capabilities.add(CATALOG[INVITATIONS], CLI)
    capabilities.activate(CATALOG[INVITATIONS], CLI)
    client.force_login(person)
    session = client.session
    session[SESSION_KEY] = PERSON
    session.save()

    restricted = [(url, kind) for url, kind in OWN if kind not in {PUBLIC, SESSION}]
    assert restricted
    for url, kind in restricted:
        if kind in permissions:
            # 405: solo admite envíos, que se prueban con cada operación.
            assert client.get(url).status_code in {200, 405}, url
        else:
            assert client.get(url).status_code == 404, url
            assert client.post(url).status_code == 404, url
    for route, method, rule in OPERATIONS:
        if rule.permission is None:
            continue
        if rule.permission in permissions:
            # Las demás se prueban con cada operación.
            if method == "get":
                assert call(client, method, route).status_code == 200, route
            continue
        # A quien no ve la organización no se le dice que existe.
        unseen = rule.within and Permission.ORGANIZATIONS_READ not in permissions
        response = call(client, method, route)
        assert response.status_code == (404 if unseen else 403), (method, route)
        assert response.json()["code"] == ("not_found" if unseen else "permission_denied")


def test_what_can_not_be_undone_asks_for_the_password() -> None:
    """Lo que no la pide y podría parecerlo se decide aquí."""
    risky = {"high", "critical"}
    found = {
        (method, route.rsplit("/", 2)[1])
        for route, method, rule in OPERATIONS
        if rule.risk in risky and not rule.recent and not public(rule)
    }
    assert found == {
        # Cortar no espera: es lo primero en un incidente.
        *(("post", "suspend"), ("post", "disable")),
        # Se deshace con otra llamada igual, como en la consola.
        ("patch", "<uuid:application_id>"),
        # Lleva la contraseña actual en el cuerpo, o el enlace que llegó al correo.
        *(("put", "password"), ("post", "finish")),
    }


def test_django_admin_is_closed_to_everyone_else(client: Client, person: User) -> None:
    RoleAssignment.objects.create(user=person, role=system_role("platform.auditor"))
    routes = [route for route, kind in ENDPOINTS if kind == OWNER and not set(route) & set("<(")]
    assert len(routes) > 10
    for route in routes:
        assert client.get(route, follow=True).redirect_chain[-1][0].startswith("/login/"), route
    client.force_login(person)
    for route in routes:
        assert client.get(route, follow=True).status_code == 404, route
