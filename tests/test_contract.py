"""Contrato de acceso: cada ruta está clasificada y se comporta como declara."""

from collections.abc import Iterator
from dataclasses import replace
from typing import Any

import pytest
from django.http import HttpRequest, HttpResponse
from django.test import Client
from django.urls import URLPattern, URLResolver, get_resolver, path
from pytest_django import Settings

from accounts.models import User
from applications.models import Application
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
from core.access import APPLICATION, PUBLIC, SESSION
from organizations.models import Organization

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
    "uuid:group_id": PERSON,
    "uuid:grant_id": PERSON,
    "uuid:invitation_id": PERSON,
    "str:code": "org.admin",
    "slug:capability": "email",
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


ENDPOINTS = [(route, access(p)) for route, p in endpoints(get_resolver().url_patterns)]
OWN = [(address(route), kind) for route, kind in ENDPOINTS if kind != OWNER]
# La API responde con códigos y no con páginas.
API = "/api/v1/"


def test_every_endpoint_is_classified() -> None:
    known = {PUBLIC, SESSION, APPLICATION, OWNER, *Permission}

    assert [route for route, kind in ENDPOINTS if kind not in known] == []
    assert len(OWN) > 10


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


@pytest.mark.parametrize(("url", "kind"), OWN)
def test_endpoint_without_session(client: Client, owner: User, url: str, kind: str) -> None:
    response = client.get(url)

    if url.startswith(API) and kind != PUBLIC:
        assert (response.status_code, client.post(url).status_code) == (401, 401)
        return
    # La de Django Admin es pública y lleva a la página de acceso con su propio destino.
    asked_to_log_in = response.headers.get("Location") == f"/login/?next={url}"
    assert asked_to_log_in is (kind != PUBLIC)
    if kind not in {PUBLIC, SESSION}:
        assert client.post(url)["Location"] == "/login/?next=/"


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
    home = Organization.objects.get(is_default=True)
    other = Organization.objects.create(id=PERSON, name="Otra", slug="otra")
    Group.objects.create(id=PERSON, organization=other, name="Grupo")
    sample = Application.objects.create(id=PERSON, organization=home, code="c", name="C")
    OAuthClient.objects.create(
        id=1,
        application=sample,
        client_type=OAuthClient.CLIENT_CONFIDENTIAL,
        authorization_grant_type=OAuthClient.GRANT_AUTHORIZATION_CODE,
        algorithm=OAuthClient.RS256_ALGORITHM,
        redirect_uris="https://c.example.org/",
    )
    capabilities.add(EMAIL, CLI)
    settings.KRONIAM = replace(settings.KRONIAM, public_url="http://testserver")
    capabilities.add(CATALOG[INVITATIONS], CLI)
    capabilities.activate(CATALOG[INVITATIONS], CLI)
    client.force_login(person)

    # Lo de las aplicaciones no se abre con ninguna sesión (test_directory.py).
    restricted = [(url, kind) for url, kind in OWN if kind not in {PUBLIC, SESSION, APPLICATION}]
    for url, kind in OWN:
        if kind == APPLICATION:
            assert client.get(url).status_code == 401, url
    assert restricted
    for url, kind in restricted:
        if kind in permissions:
            # 405: solo admite envíos, que se prueban con cada operación.
            assert client.get(url).status_code in {200, 405}, url
        else:
            denied = 403 if url.startswith(API) else 404
            assert client.get(url).status_code == denied, url
            assert client.post(url).status_code == denied, url


def test_django_admin_is_closed_to_everyone_else(client: Client, person: User) -> None:
    RoleAssignment.objects.create(user=person, role=system_role("platform.auditor"))
    routes = [route for route, kind in ENDPOINTS if kind == OWNER and not set(route) & set("<(")]
    assert len(routes) > 10
    for route in routes:
        assert client.get(route, follow=True).redirect_chain[-1][0].startswith("/login/"), route
    client.force_login(person)
    for route in routes:
        assert client.get(route, follow=True).status_code == 404, route
