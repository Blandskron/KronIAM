"""Nada mal formado acaba en un error interno, y a todo se responde lo que dice el esquema.

Cada operación recibe lo que ningún front debería enviar, con todas las capacidades activas. Una
operación nueva entra sola.
"""

import json
from base64 import b64encode
from collections import Counter
from collections.abc import Iterator
from copy import deepcopy
from typing import Any

import pytest
from allauth.mfa.models import Authenticator
from django.core.exceptions import ValidationError
from django.db import connection
from django.test import Client
from front import Agent, Front, conforms
from pytest_django import Settings
from relying import App, ask_as
from smtp_box import Mailbox
from test_contract import OPERATIONS
from test_crossing import Side, issuer, sides, values
from test_email_access import BROWSER, box, turn_on
from test_social_access import Google, active, google

from accounts.models import User
from api.schema import openapi
from applications import permissions, roles
from applications.services import ClientKind, add_client, register
from capabilities.catalog import PASSKEYS
from core.access import PUBLIC
from organizations.models import Organization

__all__ = ["active", "box", "google", "issuer", "sides"]
pytestmark = pytest.mark.django_db
NOBODY = "00000000-0000-0000-0000-000000000000"
VALUES: tuple[Any, ...] = (
    *(None, {}, [None], ["\ud800"], "\ud800", "a\0", "x" * 5000, 10**30),
    "0001-01-01T00:00:00+14:00",
)
BODIES = (b"null", b"[]", b'"x"', b"{", b"\xff", b'{"a": NaN}', b'{"\\ud800": 1}')
QUERIES = ("a%00b", "9" * 3000, "9999-12-31T23:59:59-14:00", "cD0lMDA%3D")
OAUTH_NAMES = (
    *("client_id", "client_secret", "redirect_uri", "scope", "response_type", "state", "nonce"),
    *("code_challenge", "code_challenge_method", "prompt", "max_age", "resource", "acr_values"),
    *("grant_type", "code", "code_verifier", "refresh_token", "token", "token_type_hint"),
    *("id_token_hint", "post_logout_redirect_uri", "organization"),
)
OAUTH_VALUES = ("a\0b", "http://[::1", "é" * 3000, "9" * 400)


def attempts(route: str, method: str) -> Iterator[tuple[str, bytes]]:
    """Consulta y cuerpo."""
    path = route.replace("<uuid:", "{").replace("<int:", "{").replace("<str:", "{")
    schema = openapi()
    operation = schema["paths"][path.replace("<slug:", "{").replace(">", "}")][method]
    if method == "get":
        names = [p["name"] for p in operation.get("parameters", []) if p["in"] == "query"]
        yield from ((f"?{name}={value}", b"") for name in [*names, "raro"] for value in QUERIES)
        return
    if "requestBody" not in operation:
        # No se lee: uno basta.
        yield "", b"{"
        return
    yield from (("", body) for body in BODIES)
    for media in operation["requestBody"]["content"].values():
        name = media["schema"]["$ref"].rsplit("/", 1)[1]
        fields = schema["components"]["schemas"][name]["properties"]
        yield from (("", json.dumps(dict.fromkeys(fields, value)).encode()) for value in VALUES)
        alone: tuple[Any, ...] = ({}, "\ud800", "a\0")
        yield from (("", json.dumps({one: value}).encode()) for one in fields for value in alone)


def test_a_null_character_is_never_looked_up(
    settings: Settings, owner: User, owner_client: Client
) -> None:
    """Solo se nota en PostgreSQL, que falla al buscarlo."""
    http = Client()
    cookie = f'{settings.SESSION_COOKIE_NAME}="{"a" * 20}\\000"'
    response = http.get("/api/v1/auth/", headers={"cookie": cookie})
    assert response.json()["status"] == "anonymous"
    form = {"grant_type": "authorization_code", "code": "a\0b", "client_id": "a\0b"}
    response = http.post("/oauth/token", form, headers={"origin": "https://x.example.org"})
    assert (response.status_code, response.json()["error"]) == (401, "invalid_client")
    shop = register(owner, Organization.objects.get(is_default=True), "tienda", "Tienda", "")
    editor = roles.define(owner, shop, "editor", "Editor")
    with pytest.raises(ValidationError):
        permissions.change(owner, editor, "a\0:b", True)
    listed = "/django-admin/applications/application/"
    assert owner_client.get(f"{listed}?code=tienda").status_code == 200
    assert owner_client.get(f"{listed}?code=a%00b").status_code == 404


@pytest.mark.parametrize(
    "path", ["authorize", "token", "introspect", "revoke", "userinfo", "logout"]
)
def test_oauth_does_not_fail_either(path: str, owner: User) -> None:
    app = App.create(owner, owner, resource="https://api.notas.example.org")
    api, secret = add_client(owner, app.client.application, "API", ClientKind.API, [])
    good = {"authorize": app.query(), "token": {"grant_type": "client_credentials"}}
    form, url = good.get(path, {"token": "x"}), f"/oauth/{path}"
    keys = [f"{api.client_id}:{secret}".encode(), b"\0:\0", b"\xff:"]
    right, *wrong = [f"Basic {b64encode(key).decode()}" for key in keys]
    send = app.browser.get if path in {"authorize", "userinfo", "logout"} else app.browser.post
    for authorization in (*wrong, "Basic \xff", "Basic", "Bearer \xff", "Bearer a\0b"):
        # La propia prueba falla con la excepción de la vista.
        assert send(url, form, headers={"authorization": authorization}).status_code < 500
    for name in OAUTH_NAMES:
        for value in OAUTH_VALUES:
            answer = send(url, form | {name: value}, headers={"authorization": right})
            assert answer.status_code < 500


@pytest.mark.parametrize("by_token", [False, True], ids=["con sesión", "con token"])
def test_no_operation_fails_with_what_nobody_should_send(
    owner: User,
    box: Mailbox,
    active: Google,
    sides: tuple[Side, Side],
    settings: Settings,
    by_token: bool,
) -> None:
    # Es una sola transacción: guardar la sesión mil veces en ella la haría muy lenta.
    settings.SESSION_SAVE_EVERY_REQUEST = False
    turn_on(PASSKEYS)
    alfa, _ = sides
    Authenticator.objects.create(user=alfa.member, type="webauthn", data={})
    guest, inside = Front(**BROWSER), Front(owner, **BROWSER)
    if by_token:
        token = ask_as(alfa.agent, alfa.agent_secret).json()["access_token"]
        inside = Agent(token, **BROWSER)
    seen: Counter[int] = Counter()
    for route, method, rule in OPERATIONS:
        if by_token and not rule.machines:
            continue
        found = values(alfa, alfa.organization, route, NOBODY, NOBODY)
        front = guest if rule.access == PUBLIC else inside
        front.get("auth/")
        cookies, url = deepcopy(front.http.cookies), route
        for name, value in found.items():
            url = url.replace(f"<{name}>", value)
        for query, body in attempts(route, method):
            # No ``atomic``: contar un intento exige no ir dentro de otra transacción.
            before = connection.savepoint()
            assert before
            response = front.http.generic(
                *(method.upper(), url + query, body),
                content_type="application/json",
                headers=front.headers(),
            )
            connection.savepoint_rollback(before)
            front.http.cookies = deepcopy(cookies)
            conforms(method, url + query, response)
            seen[response.status_code] += 1
    # Casi todo se rechaza por lo que lleva, no antes de mirarlo.
    assert seen[400] > (100 if by_token else 500), seen
