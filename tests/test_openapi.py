"""El esquema cuenta todo lo que hay, y los extremos de OAuth 2.0 responden lo que dice."""

from collections.abc import Iterator
from dataclasses import replace
from datetime import timedelta
from typing import Any

import pytest
from django.test import Client as Http
from django.utils import timezone
from front import conforms
from jsonschema import Draft202012Validator, FormatChecker
from oauth2_provider.settings import oauth2_settings
from pytest_django import Settings
from relying import GOODBYE, ISSUER, App
from test_contract import OPERATIONS

from accounts.attempts import AccessError
from accounts.models import User
from api import oauth
from api.errors import CODES
from api.schema import GROUPS, TAGS, openapi
from applications import machines, permissions, roles
from applications.services import ClientKind, add_client
from authorization.people import PeopleError
from core.access import MACHINE, PUBLIC
from organizations.models import Membership, Organization

pytestmark = pytest.mark.django_db
API = "https://api.example.org/"


def documented() -> Iterator[tuple[str, str, dict[str, Any]]]:
    for path, methods in openapi()["paths"].items():
        for method, found in methods.items():
            yield path, method, found


# Completo


def test_every_operation_is_documented_with_its_rule() -> None:
    schema = openapi()["paths"]
    for route, method, rule in OPERATIONS:
        path = route.replace("<uuid:", "{").replace("<int:", "{").replace("<str:", "{")
        path = path.replace("<slug:", "{").replace(">", "}")
        found = schema[path][method]
        assert found["x-kroniam"] == rule.described(), (method, path)
        # Sin sesión solo lo público, y todo envío con el token de CSRF.
        assert all("csrf" in one for one in found["security"][:1]) is (method != "get")
        assert ("session" in found["security"][0]) is (rule.access not in {PUBLIC, MACHINE})
        assert ({"machine": []} in found["security"]) is rule.machines
        assert ("401" in found["responses"]) or rule.access == PUBLIC
    assert sum(path.startswith("/api/v1/") for path, _, _ in documented()) == len(OPERATIONS)


def test_everything_is_named_and_in_its_section() -> None:
    names = [found["operationId"] for _, _, found in documented()]
    assert len(names) == len(set(names))
    for path, method, found in documented():
        assert found["summary"], (method, path)
        assert not found["summary"].endswith("."), (method, path)
        assert [tag for tag in found["tags"] if tag in TAGS], (method, path)
        for status, response in found["responses"].items():
            assert response["description"], (method, path, status)
    # Cada sección, en un solo grupo del menú, y ninguna vacía.
    grouped = [tag for group in GROUPS for tag in group["tags"]]
    assert sorted(grouped) == sorted(TAGS)
    assert {tag for _, _, found in documented() for tag in found["tags"]} == set(TAGS)


def test_the_examples_are_valid() -> None:
    """Quien los copie no recibe un 400."""
    components = openapi()["components"]
    seen = 0
    for path, method, found in documented():
        for media in found.get("requestBody", {}).get("content", {}).values():
            checker = Draft202012Validator(
                {**media["schema"], "components": components}, format_checker=FormatChecker()
            )
            for title, example in media.get("examples", {}).items():
                errors = [error.message for error in checker.iter_errors(example["value"])]
                assert not errors, (method, path, title, errors)
                seen += 1
    assert seen >= 30


def test_every_refusal_has_a_stable_code() -> None:
    def below(kind: type[Exception]) -> set[type[Exception]]:
        return {one for sub in kind.__subclasses__() for one in {sub, *below(sub)}}

    refusals = below(AccessError) | below(PeopleError)
    assert {kind for kind in refusals if kind not in CODES} == set()
    for status, code in CODES.values():
        assert 400 <= status < 500
        assert code.isascii()
        assert code == code.lower()


# OAuth 2.0 y OpenID Connect


@pytest.fixture(autouse=True)
def issuer(settings: Settings) -> Iterator[None]:
    settings.KRONIAM = replace(settings.KRONIAM, public_url=ISSUER)
    oauth2_settings.reload()
    yield
    oauth2_settings.reload()


@pytest.fixture
def app(owner: User, person: User) -> App:
    home = Organization.objects.get(is_default=True)
    Membership.objects.create(user=person, organization=home, status="active")
    app = App.create(owner, person, resource=API)
    application = app.client.application
    permissions.define(owner, application, "notas:leer", "Leer las notas")
    editor = roles.define(owner, application, "editor", "Editor")
    permissions.assign(owner, editor, ["notas:leer"])
    roles.grant(owner, editor, person, home)
    return app


def test_all_of_them_are_tried_here() -> None:
    assert set(oauth.PATHS) == {
        *("/.well-known/openid-configuration", "/oauth/jwks.json", "/oauth/authorize"),
        *("/.well-known/oauth-protected-resource/api/v1/", "/oauth/token", "/oauth/userinfo"),
        *("/oauth/introspect", "/oauth/revoke", "/oauth/logout"),
    }


def test_discovery(app: App) -> None:
    app.tokens()  # La primera firma crea la clave.
    found = {}
    for path in (
        "/.well-known/openid-configuration",
        "/.well-known/oauth-protected-resource/api/v1/",
        "/oauth/jwks.json",
    ):
        found[path] = conforms("get", path, Http().get(path))
    metadata = found["/.well-known/openid-configuration"]
    # Todo lo que anuncia existe y está documentado.
    paths = set(openapi()["paths"])
    for name, value in metadata.items():
        if name.endswith(("_endpoint", "_uri")):
            assert value.removeprefix(ISSUER) in paths, name
    asked = openapi()["components"]["schemas"]["TokenRequest"]["properties"]["grant_type"]["enum"]
    assert set(metadata["grant_types_supported"]) == set(asked)


def test_a_person_enters_and_leaves(app: App) -> None:
    path = "/oauth/authorize"
    conforms("get", path, app.ask(scope="openid profile email roles"))
    conforms("get", path, app.ask(redirect_uri="https://otra.example.org/"))
    conforms("get", path, Http().get(path, app.query()))
    code = app.code(scope="openid profile email roles", resource=API)

    given = conforms("post", "/oauth/token", app.token(code))
    renewed = conforms("post", "/oauth/token", app.refresh(given["refresh_token"]))
    assert conforms("post", "/oauth/token", app.token(code))["error"] == "invalid_grant"
    wrong = App(app.client, "otro", app.user).token("x")
    assert conforms("post", "/oauth/token", wrong)["error"] == "invalid_client"

    token = app.tokens(scope="openid profile email roles", resource=API)["access_token"]
    who = conforms("get", "/oauth/userinfo", app.userinfo(token))
    assert (who["roles"], who["permissions"]) == (["editor"], ["notas:leer"])
    conforms("get", "/oauth/userinfo", app.userinfo("inventado"))
    seen = conforms("post", "/oauth/introspect", app.introspect(token))
    assert (seen["subject_type"], seen["permissions"]) == ("person", ["notas:leer"])
    assert conforms("post", "/oauth/introspect", app.introspect("x")) == {"active": False}
    conforms("post", "/oauth/introspect", Http().post("/oauth/introspect", {"token": token}))

    conforms("post", "/oauth/revoke", app.revoke(token))
    conforms("post", "/oauth/revoke", Http().post("/oauth/revoke", {"token": token}))
    assert app.introspect(token).json() == {"active": False}
    path = "/oauth/logout"
    conforms("get", path, app.browser.get(path))
    conforms("get", path, app.browser.get(path, {"post_logout_redirect_uri": GOODBYE + "x"}))
    leaving = {"id_token_hint": given["id_token"], "post_logout_redirect_uri": GOODBYE}
    conforms("get", path, app.browser.get(path, leaving))
    assert renewed["refresh_token"] != given["refresh_token"]


def test_an_agent_calls_an_api(owner: User, app: App) -> None:
    agent, secret = add_client(
        owner,
        app.client.application,
        "Asistente",
        ClientKind.AGENT,
        [],
        expires_at=timezone.now() + timedelta(days=1),
        responsible=app.user,
    )
    machines.grant_role(owner, agent, roles.listing(owner, app.client.application)[0])
    asked = {
        **{"grant_type": "client_credentials", "resource": API},
        **{"client_id": agent.client_id, "client_secret": secret},
    }
    given = conforms("post", "/oauth/token", Http().post("/oauth/token", asked))
    other = Http().post("/oauth/token", {**asked, "resource": "https://otra.example.org/"})
    assert conforms("post", "/oauth/token", other)["error"] == "invalid_target"
    seen = conforms("post", "/oauth/introspect", app.introspect(given["access_token"]))
    assert (seen["subject_type"], seen["sub"]) == ("agent", agent.client_id)
    assert (seen["roles"], seen["permissions"]) == (["editor"], ["notas:leer"])
