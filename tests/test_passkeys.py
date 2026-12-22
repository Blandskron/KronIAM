"""Passkeys (T4-08), con un dispositivo simulado. En navegadores, test_browser.py."""

import time
from collections.abc import Iterator
from dataclasses import replace
from typing import Any

import pytest
from allauth.mfa.models import Authenticator
from authenticator import body, enroll
from conftest import PASSWORD
from django.test import Client
from oauth2_provider.settings import oauth2_settings
from passkey_device import PRESENT, Device
from pytest_django import Settings
from relying import ISSUER, App, claims_of

from accounts import second_factor
from accounts.models import User
from accounts.sessions import AUTHENTICATED_AT
from audit.models import AuditEvent
from audit.services import CLI
from authorization import people
from capabilities import services as capabilities
from capabilities.catalog import CATALOG, PASSKEYS, SECOND_FACTOR
from capabilities.services import CapabilityError, State
from organizations.models import Membership, Organization

pytestmark = pytest.mark.django_db
DOMAIN = "id.example.org"
ADD = "/account/passkeys/"
LOGIN = "/login/passkey/"


@pytest.fixture(autouse=True)
def active(owner: User, settings: Settings) -> Iterator[None]:
    settings.KRONIAM = replace(settings.KRONIAM, public_url=ISSUER)
    oauth2_settings.reload()
    turn_on(PASSKEYS)
    yield
    oauth2_settings.reload()


@pytest.fixture
def browser(person: User) -> Client:
    client = Client()
    client.post("/login/", {"email": "eva@x.org", "password": PASSWORD})
    return client


def turn_on(code: str) -> None:
    capabilities.add(CATALOG[code], CLI)
    capabilities.activate(CATALOG[code], CLI)


def device(**changes: Any) -> Device:
    return Device(**({"origin": ISSUER, "domain": DOMAIN} | changes))


def add(client: Client, found: Device, name: str = "Portátil") -> Any:
    options = client.get(ADD).context["options"]
    return client.post(ADD, {"name": name, "credential": found.create(options)})


def enter(client: Client, found: Device, target: str = "/account/") -> Any:
    options = client.get(LOGIN).context["options"]
    return client.post(LOGIN, {"credential": found.get(options), "next": target})


def inside(client: Client) -> bool:
    return "_auth_user_id" in client.session


def test_nothing_exists_until_it_is_active(browser: Client) -> None:
    capabilities.deactivate(CATALOG[PASSKEYS], CLI)
    assert Client().get(LOGIN).status_code == 404
    assert browser.get(ADD).status_code == 404
    assert "passkey" not in body(Client().get("/login/")).lower()


@pytest.mark.parametrize("url", [None, "https://93.184.215.14", "http://127.0.0.1:8000"])
def test_an_address_that_browsers_refuse_is_told(settings: Settings, url: str | None) -> None:
    settings.KRONIAM = replace(settings.KRONIAM, public_url=url)
    status = capabilities.status(CATALOG[PASSKEYS])
    assert status.state is not State.ACTIVE
    assert status.reasons
    assert Client().get(LOGIN).status_code == 404


def test_creating_and_entering(browser: Client, person: User) -> None:
    found = device()
    assert add(browser, found)["Location"] == "/account/"
    assert "Portátil" in body(browser.get("/account/"))
    client = Client()
    assert enter(client, found)["Location"] == "/account/"
    assert client.session["_auth_user_id"] == str(person.pk)
    row = Authenticator.objects.get()
    assert row.last_used_at
    event = AuditEvent.objects.filter(action="session.started", outcome="success").last()
    assert event
    assert event.metadata["via"] == "passkey"
    # Acaba de demostrar quién es: lo sensible no pide más.
    assert "options" in client.get(ADD).context


def test_creating_asks_for_the_password(browser: Client) -> None:
    session = browser.session
    session[AUTHENTICATED_AT] = int(time.time()) - 3600
    session.save()
    assert "Confirma que eres tú" in body(browser.get(ADD))


@pytest.mark.parametrize(
    "change",
    [
        {"origin": "https://malo.example"},
        {"origin": "https://otra.id.example.org"},
        {"origin": f"{ISSUER}:8443"},
        {"domain": "malo.example"},
        {"flags": PRESENT},
        {"flags": 0},
    ],
)
def test_what_does_not_fit_neither_creates_nor_enters(
    browser: Client, change: dict[str, Any]
) -> None:
    assert "No se ha podido comprobar" in body(add(browser, device(**change)))
    assert not Authenticator.objects.exists()

    found = device()
    add(browser, found)
    for name, value in change.items():
        setattr(found, name, value)
    client = Client()
    assert "No se ha podido comprobar" in body(enter(client, found))
    assert not inside(client)


def test_a_challenge_is_worth_once_and_in_its_browser(browser: Client) -> None:
    found = device()
    add(browser, found)
    client, other = Client(), Client()
    answer = found.get(client.get(LOGIN).context["options"])
    other.get(LOGIN)
    other.post(LOGIN, {"credential": answer})
    assert not inside(other)
    client.post(LOGIN, {"credential": answer})
    assert inside(client)
    client.post("/logout/")
    client.post(LOGIN, {"credential": answer})
    assert not inside(client)

    late = Client()
    answer = found.get(late.get(LOGIN).context["options"])
    session = late.session
    session["passkey_entering"] = session["passkey_entering"] | {"at": time.time() - 301}
    session.save()
    late.post(LOGIN, {"credential": answer})
    assert not inside(late)


@pytest.mark.parametrize("answer", ["", "nada", "[]", "{}", '{"response": 1}', '{"id": "x"}'])
def test_nonsense_is_refused_without_breaking(browser: Client, answer: str) -> None:
    for client, page in ((Client(), LOGIN), (browser, ADD)):
        client.get(page)
        response = client.post(page, {"credential": answer, "name": "x"})
        assert response.status_code == 200
    assert not Authenticator.objects.exists()


def test_another_key_or_another_person_does_not_enter(browser: Client, owner: User) -> None:
    found = device()
    add(browser, found)
    impostor = device(id=found.id, user=found.user)
    client = Client()
    enter(client, impostor)
    assert not inside(client)
    # La clave es buena, pero dice ser otra persona.
    from fido2.utils import websafe_encode

    found.user = websafe_encode(owner.pk.bytes)
    enter(client, found)
    assert not inside(client)


def test_a_counter_that_goes_back_is_a_copy(browser: Client) -> None:
    found = device(counter=5)
    add(browser, found)
    client = Client()
    found.counter = 6
    enter(client, found)
    assert inside(client)
    for counter in (6, 3, 0):
        found.counter = counter
        client = Client()
        enter(client, found)
        assert not inside(client)


def test_a_suspended_person_does_not_enter(browser: Client, person: User) -> None:
    found = device()
    add(browser, found)
    User.objects.filter(pk=person.pk).update(status=User.Status.SUSPENDED)
    client = Client()
    enter(client, found)
    assert not inside(client)


# Con el segundo factor


def test_it_is_worth_two_factors(browser: Client, owner: User, person: User) -> None:
    found = device()
    add(browser, found)
    enroll(browser)
    turn_on(SECOND_FACTOR)
    client = Client()
    assert enter(client, found)["Location"] == "/account/"
    assert client.get("/account/").status_code == 200
    # Activar o retirar los códigos no toca las passkeys.
    client.post("/account/second-factor/remove/")
    assert not second_factor.enabled(person)
    assert Authenticator.objects.get().type == "webauthn"
    assert client.get("/account/").status_code == 200

    Membership.objects.create(
        user=person,
        organization=Organization.objects.get(is_default=True),
        status=Membership.Status.ACTIVE,
    )
    app = App.create(owner, person)
    app.browser = client
    _, claims = claims_of(app.tokens()["id_token"])
    assert (claims["amr"], claims["acr"]) == (["pop", "mfa"], "2")


def test_confirming_with_the_password_keeps_it(browser: Client) -> None:
    found = device()
    add(browser, found)
    turn_on(SECOND_FACTOR)
    client = Client()
    enter(client, found)
    session = client.session
    session[AUTHENTICATED_AT] = int(time.time()) - 3600
    session.save()
    client.post(ADD, {"confirm_password": PASSWORD, "confirm_method": "GET"})
    assert client.get("/account/").status_code == 200


def test_an_owner_can_withdraw_them(browser: Client, owner: User, person: User) -> None:
    found = device()
    add(browser, found)
    people.remove_second_factor(owner, person)
    assert not Authenticator.objects.exists()
    client = Client()
    enter(client, found)
    assert not inside(client)


# Retirar


def test_removing_one_of_mine(browser: Client, owner_client: Client) -> None:
    found = device()
    add(browser, found)
    row = Authenticator.objects.get()
    session = owner_client.session
    session[AUTHENTICATED_AT] = int(time.time())
    session.save()
    owner_client.post(f"{ADD}{row.pk}/remove/")
    assert Authenticator.objects.exists()
    browser.post(f"{ADD}{row.pk}/remove/")
    assert not Authenticator.objects.exists()
    actions = set(AuditEvent.objects.values_list("action", flat=True))
    assert {"passkey.added", "passkey.removed"} <= actions


def test_the_only_way_in_stays(browser: Client, person: User) -> None:
    found = device()
    add(browser, found)
    person.set_unusable_password()
    person.save()
    client = Client()
    enter(client, found)
    row = Authenticator.objects.get()
    client.post(f"{ADD}{row.pk}/remove/")
    assert "única forma de entrar" in body(client.get("/account/"))
    assert Authenticator.objects.count() == 1


def test_they_stay_on_while_the_only_owner_depends_on_them(owner: User) -> None:
    client = Client()
    client.post("/login/", {"email": "ana@x.org", "password": PASSWORD})
    add(client, device())
    owner.set_unusable_password()
    owner.save()
    with pytest.raises(CapabilityError, match="Ningún propietario"):
        capabilities.deactivate(CATALOG[PASSKEYS], CLI)
    assert capabilities.in_use(PASSKEYS)


def test_there_is_a_maximum(browser: Client) -> None:
    for number in range(10):
        add(browser, device(), str(number))
    assert "hasta 10" in body(add(browser, device()))
    assert Authenticator.objects.count() == 10


def test_after_moving_to_another_domain_the_page_says_so(
    browser: Client, settings: Settings
) -> None:
    add(browser, device())
    settings.KRONIAM = replace(settings.KRONIAM, public_url="https://nuevo.example.org")
    assert "No sirve: es de id.example.org" in body(browser.get("/account/"))
