"""Alta directa desde una aplicación con ``prompt=create`` (ADR-28)."""

from collections.abc import Iterator
from dataclasses import replace
from typing import Any
from urllib.parse import parse_qs, quote, urlsplit

import pytest
from django.test import Client as Http
from oauth2_provider.settings import oauth2_settings
from pytest_django import Settings
from relying import CALLBACK, ISSUER, App, claims_of, params_of
from smtp_box import Mailbox, mailbox
from test_email_access import BROWSER, FORM, NEW, link, neutral, text, turn_on

from accounts.models import User
from applications.services import set_first_party
from audit.services import CLI
from capabilities import services as capabilities
from capabilities.catalog import CATALOG, SIGNUP
from capabilities.email import EMAIL
from oidc.models import AuthorizationCode

pytestmark = pytest.mark.django_db


@pytest.fixture(autouse=True)
def issuer(owner: User, settings: Settings) -> Iterator[None]:
    settings.KRONIAM = replace(settings.KRONIAM, public_url=ISSUER)
    settings.ALLOWED_HOSTS = ["*"]
    oauth2_settings.reload()
    yield
    oauth2_settings.reload()


@pytest.fixture
def box(issuer: None) -> Iterator[Mailbox]:
    with mailbox() as found:
        capabilities.add(EMAIL, CLI)
        values = {"host": "127.0.0.1", "port": str(found.port), "security": "none"}
        capabilities.configure(EMAIL, values | {"sender": "iam@example.org"}, CLI)
        assert capabilities.check(EMAIL, CLI, "ana@x.org") == ""
        capabilities.activate(EMAIL, CLI)
        turn_on(SIGNUP)
        found.messages.clear()
        yield found


@pytest.fixture
def app(owner: User) -> App:
    return App.create(owner, owner)


def supported() -> list[str]:
    found: list[str] = (
        Http().get("/.well-known/openid-configuration").json()["prompt_values_supported"]
    )
    return found


def start(app: App, **changes: str | None) -> tuple[Http, Any]:
    browser = Http(**BROWSER)
    return browser, browser.get("/oauth/authorize", app.query(prompt="create", **changes))


def finish(browser: Http, box: Mailbox, asked: Any, email: str = "luis@x.org") -> Any:
    """Del formulario del correo a la vuelta a la aplicación. Devuelve esa última respuesta."""
    assert browser.get(asked["Location"]).status_code == 200
    browser.post(asked["Location"], {"email": email})
    done = browser.post(link(box, "/signup/"), {"display_name": "Luis", **FORM})
    assert done["Location"] == "/login/"
    entered = browser.post("/login/", {"email": email, "password": NEW})
    return browser.get(entered.context["url"])


def test_it_is_announced_only_with_open_signup(app: App, box: Mailbox) -> None:
    assert supported() == ["consent", "create", "login", "none", "select_account"]
    capabilities.deactivate(CATALOG[SIGNUP], CLI)
    assert "create" not in supported()
    # Como cualquier otro valor que no se admite.
    _, asked = start(app)
    unknown = app.ask(prompt="invent")
    assert asked["Location"].startswith(CALLBACK)
    assert params_of(asked) == params_of(unknown)
    assert params_of(asked)["error"] == "invalid_request"


def test_it_creates_the_account_and_returns(app: App, box: Mailbox) -> None:
    browser, asked = start(app)
    assert asked["Location"].startswith("/signup/?next=")
    assert "Crear una cuenta" in text(browser.get(asked["Location"]))

    # Ya no pide crear nada: es la petición de siempre, con su permiso.
    page = finish(browser, box, asked)
    assert "Entrar en Notas" in text(page)
    query = page.wsgi_request.GET
    assert "prompt" not in query
    form = {"decision": "allow"}
    back = browser.post(page.wsgi_request.get_full_path(), form)
    answer = params_of(back)
    assert (answer["state"], answer["iss"]) == ("s1", ISSUER)
    # PKCE, retorno y nonce son los de la primera petición.
    data = app.token(answer["code"]).json()
    _, claims = claims_of(data["id_token"])
    assert claims["nonce"] == "n1"
    assert claims["sub"] == str(User.objects.get(email="luis@x.org").pk)


def test_an_own_application_never_shows_kroniam(owner: User, app: App, box: Mailbox) -> None:
    set_first_party(owner, app.client.application, True)
    browser, asked = start(app)
    page = text(browser.get(asked["Location"]))
    assert "KronIAM" not in page
    assert "<title>Crear una cuenta · Notas</title>" in page
    # Sin página de permiso: de la contraseña a la aplicación.
    back = finish(browser, box, asked)
    assert back["Location"].startswith(CALLBACK + "?")
    assert app.token(params_of(back)["code"]).status_code == 200


@pytest.mark.parametrize("first_party", [True, False])
def test_with_a_session_it_says_who_enters(
    owner: User, app: App, box: Mailbox, first_party: bool
) -> None:
    """Ni cierra la sesión ni entra en silencio con una cuenta que quizá no quería."""
    set_first_party(owner, app.client.application, first_party)
    app.decide("allow")
    before = AuthorizationCode.objects.count()
    page = app.ask(prompt="create")
    assert page.status_code == 200
    assert f"Entras como {app.user.email}" in text(page)
    assert AuthorizationCode.objects.count() == before

    assert "code" in params_of(app.decide("allow", prompt="create"))
    assert params_of(app.decide("deny", prompt="create"))["error"] == "access_denied"
    assert app.browser.get("/account/").status_code == 200

    # Si no era esa, sale y entra con otra sin volver a empezar.
    app.ask(prompt="create")
    assert app.browser.post("/logout/")["Location"] == "/login/"
    target = app.browser.get("/login/").context["next"]
    assert target.startswith("/oauth/authorize?")
    assert "prompt" not in target


@pytest.mark.parametrize("other", ["none", "login", "consent", "select_account"])
def test_it_goes_alone(app: App, box: Mailbox, other: str) -> None:
    for browser in (Http(), app.browser):
        asked = browser.get("/oauth/authorize", app.query(prompt=f"create {other}"))
        assert params_of(asked)["error"] == "invalid_request"


def test_another_return_goes_nowhere(app: App, box: Mailbox) -> None:
    for uri in (CALLBACK + "/", "https://malo.example/", None):
        _, asked = start(app, redirect_uri=uri)
        assert asked.status_code == 400
        assert "Location" not in asked
    # Cambiarlo mientras se crea la cuenta tampoco sirve: se comprueba entero al volver.
    _, asked = start(app)
    waiting = parse_qs(urlsplit(asked["Location"]).query)["next"][0]
    changed = waiting.replace(quote(CALLBACK, safe=""), quote("https://malo.example/", safe=""))
    assert changed != waiting
    assert app.browser.get(changed).status_code == 400
    # Ni un destino de otro sitio.
    page = Http().get("/signup/", {"next": "https://malo.example/"})
    assert 'value="https://malo' not in text(page)


def test_it_never_says_who_has_an_account(app: App, box: Mailbox, person: User) -> None:
    seen = []
    for email in (person.email, "nadie@x.org"):
        browser, asked = start(app)
        seen.append(neutral(browser.post(asked["Location"], {"email": email})))
    assert seen[0] == seen[1]
    assert User.objects.filter(email=person.email).count() == 1
    # Quien ya tenía cuenta entra con ella y acaba en la aplicación.
    page = text(browser.get(asked["Location"]))
    assert 'href="/login/?next=/oauth/authorize' in page or "/login/?next=%2Foauth" in page


def test_turning_signup_off_midway_keeps_the_request(app: App, box: Mailbox) -> None:
    """Desactivar el registro a medias no rompe la petición que espera."""
    browser, asked = start(app)
    browser.post(asked["Location"], {"email": "luis@x.org"})
    url = link(box, "/signup/")
    browser.post(url, {"display_name": "Luis", **FORM})
    capabilities.deactivate(CATALOG[SIGNUP], CLI)
    entered = browser.post("/login/", {"email": "luis@x.org", "password": NEW})
    assert "Entrar en Notas" in text(browser.get(entered.context["url"]))
