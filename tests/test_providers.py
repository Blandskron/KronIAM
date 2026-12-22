"""GitHub, Microsoft y OpenID Connect genérico (T4-07), simulados. Google va aparte."""

import json
import time
from collections.abc import Callable
from dataclasses import dataclass, field, replace
from typing import Any
from urllib.parse import parse_qs, urlsplit

import jwt
import pytest
import requests
from allauth.socialaccount.models import SocialAccount
from authenticator import body
from django.test import Client
from pytest_django import Settings

from accounts.models import User
from accounts.sessions import AUTHENTICATED_AT
from audit.services import CLI
from capabilities import services as capabilities
from capabilities.catalog import CATALOG, GITHUB, MICROSOFT, OIDC, PROVIDERS, SIGNUP
from capabilities.services import InvalidValuesError
from core import outbound
from social_access import providers, services
from social_access.adapter import KNOWN, SocialAccessAdapter
from social_access.providers import PERSONAL, Identity, ProviderError

pytestmark = pytest.mark.django_db
ORIGIN = "https://id.example.org"
TENANT = "11111111-2222-3333-4444-555555555555"
OTHER = "99999999-2222-3333-4444-555555555555"
APP = "aaaaaaaa-2222-3333-4444-555555555555"
ISSUER = "https://sso.example.org/realms/uno"
VALUES = {
    GITHUB: {"client_id": "Iv1.abc", "client_secret": "s3creto"},
    MICROSOFT: {"client_id": APP, "client_secret": "s3creto", "tenant": "organizations"},
    OIDC: {
        "client_id": "kron:iam",
        "client_secret": "s3/creto",
        "issuer": ISSUER,
        "label": "Acme",
        "domains": "acme.org",
    },
}


@dataclass
class World:
    """Lo que contesta cada dirección, y lo que se pidió."""

    answers: dict[str, Any] = field(default_factory=dict)
    asked: list[tuple[str, str, dict[str, Any]]] = field(default_factory=list)

    def request(self, method: str, url: str, **options: Any) -> requests.Response:
        self.asked.append((method, url, options))
        answer = self.answers.get(url)
        if answer is None:
            raise requests.ConnectionError(url)
        response = requests.Response()
        response.status_code = 200
        response.headers["Content-Type"] = "application/json"
        response._content = json.dumps(answer).encode()
        return response

    def get(self, url: str, **options: Any) -> requests.Response:
        return self.request("GET", url, **options)

    def __enter__(self) -> World:
        return self

    def __exit__(self, *_: object) -> None:
        pass


@pytest.fixture
def world(owner: User, monkeypatch: pytest.MonkeyPatch, settings: Settings) -> World:
    settings.KRONIAM = replace(settings.KRONIAM, public_url=ORIGIN)
    found = World()
    monkeypatch.setattr(SocialAccessAdapter, "get_requests_session", lambda _: found)
    monkeypatch.setattr(outbound, "addresses", lambda *_: ["93.184.215.14"])
    found.answers[f"{ISSUER}/.well-known/openid-configuration"] = {
        "issuer": ISSUER,
        "authorization_endpoint": f"{ISSUER}/auth?tema=1",
        "token_endpoint": f"{ISSUER}/token",
    }
    return found


def turn_on(code: str, **changes: str) -> None:
    capability = CATALOG[code]
    capabilities.add(capability, CLI)
    capabilities.configure(capability, VALUES[code] | changes, CLI)
    _, revision = capabilities.latest(capability)
    assert revision
    capabilities.finish_trial(capability, revision.pk, "", CLI)
    capabilities.activate(capability, CLI)


def go(client: Client, code: str) -> dict[str, str]:
    response = client.post(f"/login/with/{code}/")
    parts = urlsplit(response.context["url"])
    found = {key: values[0] for key, values in parse_qs(parts.query).items()}
    return found | {"to": f"{parts.scheme}://{parts.netloc}{parts.path}"}


def come_back(client: Client, code: str, asked: dict[str, str], **extra: str) -> Any:
    query = {"state": asked["state"], "code": "abc"} | extra
    return client.get(f"/login/with/{code}/callback/", query)


def token(asked: dict[str, str], **claims: Any) -> dict[str, Any]:
    now = int(time.time())
    data = {
        "aud": asked["client_id"],
        "sub": "u1",
        "iat": now,
        "exp": now + 600,
        "nonce": asked["nonce"],
        "email": "eva@acme.org",
        "email_verified": True,
    } | claims
    return {"access_token": "x", "id_token": jwt.encode(data, "x" * 32, algorithm="HS256")}


def inside(client: Client) -> bool:
    return "_auth_user_id" in client.session


def link(user: User, code: str, identity: Identity) -> None:
    uid = providers.PROVIDERS[code].uid(identity)
    SocialAccount.objects.create(user=user, provider=code, uid=uid, extra_data={"label": ""})


# Todos


def test_every_provider_follows_the_same_rules(world: World) -> None:
    for code in PROVIDERS:
        capability = CATALOG[code]
        assert capability.trial
        assert capability.needs_test
        assert "client_id" in capability.bound
        assert dict(capability.given())["Dirección de vuelta"].startswith(ORIGIN)
        assert Client().post(f"/login/with/{code}/").status_code == 404
    assert Client().post("/login/with/otro/").status_code == 404
    assert Client().get("/login/with/otro/callback/").status_code == 404
    assert "issuer" in CATALOG[OIDC].bound


def test_one_provider_cannot_answer_for_another(world: World, person: User) -> None:
    turn_on(GITHUB)
    turn_on(OIDC)
    client = Client()
    asked = go(client, GITHUB)
    assert come_back(client, OIDC, asked).status_code == 400
    assert not inside(client)


# GitHub


def test_github_asks_for_no_scope_and_goes_by_number(world: World, person: User) -> None:
    turn_on(GITHUB)
    link(person, GITHUB, Identity("https://github.com", "42"))
    client = Client()
    asked = go(client, GITHUB)
    assert asked["to"] == "https://github.com/login/oauth/authorize"
    assert "scope" not in asked
    assert "nonce" not in asked
    assert asked["code_challenge_method"] == "S256"
    world.answers["https://github.com/login/oauth/access_token"] = {"access_token": "gho_x"}
    world.answers["https://api.github.com/user"] = {"id": 42, "login": "otro-nombre"}
    come_back(client, GITHUB, asked)
    assert client.session["_auth_user_id"] == str(person.pk)
    _, _, options = world.asked[-1]
    assert options["headers"]["Authorization"] == "Bearer gho_x"
    assert "gho_x" not in str(list(SocialAccount.objects.values()))


@pytest.mark.parametrize("answer", [{}, {"id": "42"}, {"id": True}, {"message": "Bad"}])
def test_github_without_a_number_is_nobody(
    world: World, person: User, answer: dict[str, Any]
) -> None:
    turn_on(GITHUB)
    client = Client()
    asked = go(client, GITHUB)
    world.answers["https://github.com/login/oauth/access_token"] = {"access_token": "gho_x"}
    world.answers["https://api.github.com/user"] = answer
    assert come_back(client, GITHUB, asked).status_code == 400
    assert not inside(client)


# Microsoft


def microsoft(world: World, asked: dict[str, str], tenant: str = TENANT, **claims: Any) -> None:
    issuer = f"https://login.microsoftonline.com/{tenant}/v2.0"
    url = asked["to"].replace("/authorize", "/token")
    world.answers[url] = token(asked, **({"iss": issuer, "tid": tenant} | claims))


@pytest.mark.parametrize(
    ("chosen", "tenant", "enters"),
    [
        ("organizations", TENANT, True),
        ("organizations", PERSONAL, False),
        ("consumers", PERSONAL, True),
        ("consumers", TENANT, False),
        ("common", PERSONAL, True),
        (TENANT, TENANT, True),
        (TENANT, OTHER, False),
    ],
)
def test_microsoft_only_from_the_chosen_directory(
    world: World, person: User, chosen: str, tenant: str, enters: bool
) -> None:
    turn_on(MICROSOFT, tenant=chosen)
    issuer = f"https://login.microsoftonline.com/{tenant}/v2.0"
    link(person, MICROSOFT, Identity(issuer, "u1"))
    client = Client()
    asked = go(client, MICROSOFT)
    assert asked["to"] == f"https://login.microsoftonline.com/{chosen}/oauth2/v2.0/authorize"
    microsoft(world, asked, tenant)
    come_back(client, MICROSOFT, asked)
    assert inside(client) is enters


@pytest.mark.parametrize(
    "claims",
    [
        {"iss": f"https://login.microsoftonline.com/{OTHER}/v2.0"},
        {"iss": "https://malo.example/v2.0"},
        {"tid": "nada"},
        {"nonce": "otro"},
        {"azp": "otro"},
        {"aud": "otro"},
        {"exp": 1000},
    ],
)
def test_a_microsoft_token_that_does_not_fit(
    world: World, person: User, claims: dict[str, Any]
) -> None:
    turn_on(MICROSOFT)
    link(person, MICROSOFT, Identity(f"https://login.microsoftonline.com/{TENANT}/v2.0", "u1"))
    client = Client()
    asked = go(client, MICROSOFT)
    microsoft(world, asked, **claims)
    assert come_back(client, MICROSOFT, asked).status_code == 400
    assert not inside(client)


def test_the_same_sub_in_another_directory_is_another_person(world: World, person: User) -> None:
    turn_on(MICROSOFT)
    link(person, MICROSOFT, Identity(f"https://login.microsoftonline.com/{TENANT}/v2.0", "u1"))
    client = Client()
    asked = go(client, MICROSOFT)
    microsoft(world, asked, OTHER)
    come_back(client, MICROSOFT, asked)
    assert not inside(client)


# OpenID Connect


def test_a_generic_provider_from_start_to_finish(world: World, person: User) -> None:
    turn_on(OIDC)
    link(person, OIDC, Identity(ISSUER, "u1"))
    client = Client()
    page = body(client.get("/login/"))
    assert "Entrar con Acme" in page
    asked = go(client, OIDC)
    # Conserva la consulta que ya traía.
    assert (asked["to"], asked["tema"]) == (f"{ISSUER}/auth", "1")
    world.answers[f"{ISSUER}/token"] = token(asked, iss=ISSUER)
    come_back(client, OIDC, asked, iss=ISSUER)
    assert client.session["_auth_user_id"] == str(person.pk)
    # Sin decir cómo, la norma manda identificarse en la cabecera, y codificado.
    _, _, options = world.asked[-1]
    assert (options["auth"].username, options["auth"].password) == ("kron%3Aiam", "s3%2Fcreto")
    assert "client_secret" not in options["data"]


@pytest.mark.parametrize(
    ("claims", "extra"),
    [
        ({"iss": "https://malo.example"}, {}),
        ({"iss": ISSUER, "aud": "otro"}, {}),
        ({"iss": ISSUER, "nonce": "otro"}, {}),
        ({"iss": ISSUER}, {"iss": "https://malo.example"}),
    ],
)
def test_a_generic_token_that_does_not_fit(
    world: World, person: User, claims: dict[str, Any], extra: dict[str, str]
) -> None:
    turn_on(OIDC)
    link(person, OIDC, Identity(ISSUER, "u1"))
    client = Client()
    asked = go(client, OIDC)
    world.answers[f"{ISSUER}/token"] = token(asked, **claims)
    assert come_back(client, OIDC, asked, **extra).status_code == 400
    assert not inside(client)


def test_another_issuer_with_the_same_sub_is_another_person() -> None:
    assert providers.generic_uid(Identity(ISSUER, "u1")) != providers.generic_uid(
        Identity("https://otro.example", "u1")
    )


@pytest.mark.parametrize(
    "change",
    [
        {"issuer": "https://otro.example"},
        {"token_endpoint": "http://sso.example.org/token"},
        {"token_endpoint": None},
        {"authorization_endpoint": "javascript:alert(1)"},
        {"authorization_endpoint": "https://a@sso.example.org/"},
    ],
)
def test_a_discovery_that_does_not_fit(world: World, change: dict[str, Any]) -> None:
    world.answers[f"{ISSUER}/.well-known/openid-configuration"] |= change
    with pytest.raises(ProviderError) as error:
        providers.discover(ISSUER)
    assert error.value.reason == "discovery"


def test_the_trial_says_that_the_issuer_is_private(
    world: World, owner_client: Client, monkeypatch: pytest.MonkeyPatch
) -> None:
    def private(*_: object) -> list[str]:
        raise outbound.PrivateAddressError

    monkeypatch.setattr(outbound, "addresses", private)
    capabilities.add(CATALOG[OIDC], CLI)
    capabilities.configure(CATALOG[OIDC], VALUES[OIDC], CLI)
    session = owner_client.session
    session[AUTHENTICATED_AT] = int(time.time())
    session.save()
    owner_client.post(f"/console/capabilities/{OIDC}/check/")
    page = body(owner_client.get(f"/console/capabilities/{OIDC}/"))
    assert "KRONIAM_PRIVATE_PROVIDERS" in page
    assert world.asked == []


@pytest.mark.parametrize(
    "issuer", ["http://sso.example.org", "https://", "https://a:b@x.org", "https://x.org/#a", "x"]
)
def test_an_issuer_has_to_be_an_https_address(world: World, issuer: str) -> None:
    capabilities.add(CATALOG[OIDC], CLI)
    with pytest.raises(InvalidValuesError):
        capabilities.configure(CATALOG[OIDC], VALUES[OIDC] | {"issuer": issuer}, CLI)


def test_a_new_issuer_needs_its_secret_again(world: World) -> None:
    turn_on(OIDC)
    changed = VALUES[OIDC] | {"issuer": "https://otro.example", "client_secret": ""}
    with pytest.raises(InvalidValuesError):
        capabilities.configure(CATALOG[OIDC], changed, CLI)


def test_only_known_servers_skip_the_guard(settings: Settings) -> None:
    session = SocialAccessAdapter().get_requests_session()
    for host in KNOWN:
        assert type(session.get_adapter(f"https://{host}/x")).__name__ == "HTTPAdapter"
    for url in (
        "https://github.com.malo.example/",
        "https://sso.example.org/",
        "https://github.com@x/",
    ):
        assert type(session.get_adapter(url)).__name__ == "_GuardedAdapter"
    assert type(session.get_adapter("http://github.com/")).__name__ == "_RefusingAdapter"


# Quién puede crear una cuenta


@pytest.mark.parametrize(
    ("code", "claims", "created"),
    [
        (OIDC, {}, True),
        (OIDC, {"email": "eva@otro.org"}, False),
        (OIDC, {"email_verified": False}, False),
        (MICROSOFT, {}, False),
        (MICROSOFT, {"xms_edov": True}, True),
        (MICROSOFT, {"xms_edov": False}, False),
    ],
)
def test_signup_only_with_an_email_the_provider_answers_for(
    world: World,
    monkeypatch: pytest.MonkeyPatch,
    code: str,
    claims: dict[str, Any],
    created: bool,
) -> None:
    turn_on(code)
    usable: Callable[[str], bool] = capabilities.in_use
    monkeypatch.setattr(services, "in_use", lambda c: c == SIGNUP or usable(c))
    client = Client()
    asked = go(client, code)
    if code == OIDC:
        world.answers[f"{ISSUER}/token"] = token(asked, iss=ISSUER, **claims)
    else:
        microsoft(world, asked, **claims)
    come_back(client, code, asked)
    assert User.objects.filter(email="eva@acme.org").exists() is created
    assert inside(client) is created
