"""Aplicaciones propias (ADR-25): quien entra ve la aplicación y no a KronIAM."""

import time
from collections.abc import Iterator
from dataclasses import replace
from typing import Any

import pytest
from django.core.exceptions import PermissionDenied
from django.test import Client as Http
from oauth2_provider.settings import oauth2_settings
from pytest_django import Settings
from relying import CALLBACK, GOODBYE, ISSUER, App, params_of

from accounts.models import User
from accounts.sessions import AUTHENTICATED_AT
from applications import services as applications
from applications.models import Application
from applications.services import ClientKind
from audit.models import AuditEvent
from authorization import people
from oidc.models import Consent
from organizations.models import Membership, Organization

pytestmark = pytest.mark.django_db
PASSWORD = "caballo grapa correcto bateria"


@pytest.fixture(autouse=True)
def issuer(owner: User, settings: Settings) -> Iterator[None]:
    settings.KRONIAM = replace(settings.KRONIAM, public_url=ISSUER)
    oauth2_settings.reload()
    yield
    oauth2_settings.reload()


@pytest.fixture
def app(owner: User, person: User) -> App:
    home = Organization.objects.get(is_default=True)
    Membership.objects.create(user=person, organization=home, status=Membership.Status.ACTIVE)
    made = App.create(owner, person)
    applications.set_first_party(owner, made.client.application, True)
    made.client.refresh_from_db()
    return made


def text(response: Any) -> str:
    return str(response.content.decode())


def test_who_enters_never_sees_kroniam(app: App) -> None:
    browser = Http()
    asked = browser.get("/oauth/authorize", app.query())
    page = browser.get(asked["Location"])
    assert "Entrar en Notas" in text(page)
    assert "<title>Entrar · Notas</title>" in text(page)
    for mark in ("KronIAM", "BLANDSKRON"):
        assert mark not in text(page)

    wrong = {"email": app.user.email, "password": "no es", "next": page.context["next"]}
    failed = text(browser.post("/login/", wrong))
    assert "Entrar en Notas" in failed
    assert "KronIAM" not in failed

    entered = browser.post("/login/", wrong | {"password": PASSWORD})
    # Sin página de permiso: del acceso a la aplicación.
    answer = params_of(browser.get(entered.context["url"]))
    assert app.token(answer["code"]).status_code == 200
    # Pero queda anotado, y lo ve en su cuenta.
    assert Consent.objects.get().user == app.user
    assert "code" in params_of(browser.get("/oauth/authorize", app.query(prompt="none")))


def test_only_the_operator_lends_the_password_page(app: App, owner: User) -> None:
    """Una aplicación ajena no se presenta como quien pide la contraseña."""
    applications.set_first_party(owner, app.client.application, False)
    browser = Http()
    page = text(browser.get(browser.get("/oauth/authorize", app.query())["Location"]))
    assert "Notas" not in page.split("<main")[1].split("<form")[0]
    assert "KronIAM" in page
    assert "Permitir" in text(app.ask())


@pytest.mark.parametrize(
    "target",
    [
        "/oauth/authorize?client_id=nadie",
        "/oauth/authorize?client_id=%00",
        "/oauth/authorize?client_id={id}&client_id=otro",
        "/account/?client_id={id}",
        "https://malo.example/oauth/authorize?client_id={id}",
        "//[",
    ],
)
def test_nothing_else_changes_the_name(app: App, target: str) -> None:
    page = Http().get("/login/", {"next": target.format(id=app.client.client_id)})
    assert "Entrar en" not in text(page)
    assert "KronIAM" in text(page)


def test_a_disabled_application_lends_no_name(app: App, owner: User) -> None:
    browser = Http()
    address = browser.get("/oauth/authorize", app.query())["Location"]
    applications.set_active(owner, app.client.application, False)
    assert "Entrar en Notas" not in text(browser.get(address))


def test_who_loses_the_way_ends_in_the_application(app: App) -> None:
    """Tras recuperar la contraseña se vuelve a «Entrar» sin ``next``."""
    browser = Http()
    browser.get("/oauth/authorize", app.query())
    page = browser.get("/login/")
    assert "Entrar en Notas" in text(page)
    entered = browser.post("/login/", {"email": app.user.email, "password": PASSWORD})
    arrived = browser.get(entered.context["url"])
    assert arrived["Location"].startswith(CALLBACK)
    # Ya llegó: la siguiente visita es a KronIAM.
    assert browser.cookies["kroniam_entry"].value == ""


def test_a_changed_cookie_is_ignored(app: App) -> None:
    browser = Http()
    browser.get("/oauth/authorize", app.query())
    browser.cookies["kroniam_entry"] = browser.cookies["kroniam_entry"].value + "x"
    assert "Entrar en Notas" not in text(browser.get("/login/"))


def test_a_local_frontend_still_asks(owner: User, app: App) -> None:
    """Cualquier programa del equipo puede escuchar en ese puerto (RFC 8252, 8.6)."""
    spa = App.create(owner, app.user, "spa", ClientKind.FRONTEND)
    applications.set_first_party(owner, spa.client.application, True)
    assert "code" in params_of(spa.ask())
    local = "http://localhost:8003/"
    applications.set_redirects(owner, spa.client, [local])
    Consent.objects.all().delete()
    assert "Continuar" in text(spa.ask(redirect_uri=local))


def test_several_organizations_are_chosen_once(app: App, owner: User) -> None:
    other = Organization.objects.create(name="Taller", slug="taller")
    Membership.objects.create(user=app.user, organization=other, status=Membership.Status.ACTIVE)
    applications.give(owner, app.client.application, other)
    page = text(app.ask())
    assert "Taller" in page
    assert "Continuar" in page
    assert "podrá:" not in page
    assert "KronIAM" not in page
    app.code_for(other)
    assert "code" in params_of(app.ask())


# Salida


def leave(app: App, **params: str) -> Any:
    return app.browser.get("/oauth/logout", {"post_logout_redirect_uri": GOODBYE, **params})


def test_leaving_the_application_leaves_everything(app: App) -> None:
    hint = params_of(app.ask())["code"]
    token = app.token(hint).json()["id_token"]
    # Sin prueba de quién es, un enlace cualquiera podría sacarla: pregunta.
    page = text(leave(app, client_id=app.client.client_id))
    assert "Salir de Notas" in page
    assert "KronIAM" not in page
    assert "_auth_user_id" in app.browser.session

    assert leave(app, id_token_hint=token)["Location"] == GOODBYE
    assert "_auth_user_id" not in app.browser.session
    assert AuditEvent.objects.filter(action="session.ended").exists()


def test_the_token_of_another_person_closes_nothing(app: App, owner: User) -> None:
    token = app.token(params_of(app.ask())["code"]).json()["id_token"]
    app.browser.force_login(owner)
    assert leave(app, id_token_hint=token).status_code == 200
    assert "_auth_user_id" in app.browser.session


# Quién lo decide


def test_only_for_the_whole_platform(owner: User, person: User) -> None:
    home = Organization.objects.get(is_default=True)
    Membership.objects.create(user=person, organization=home, status=Membership.Status.ACTIVE)
    people.assign_role(owner, person, "org.admin", home)
    application = applications.register(person, home, "suya", "Suya")
    with pytest.raises(PermissionDenied):
        applications.set_first_party(person, application, True)
    with pytest.raises(PermissionDenied):
        applications.register(person, home, "otra", "Otra", first_party=True)
    browser = Http()
    browser.force_login(person)
    session = browser.session
    session[AUTHENTICATED_AT] = int(time.time())
    session.save()
    form = {"name": "Mia", "code": "mia", "resource": "", "first_party": "on"}
    assert "first_party" not in text(browser.get("/console/applications/new/"))
    browser.post("/console/applications/new/", form)
    everywhere = Application.objects.across_organizations()
    assert not everywhere.get(code="mia").first_party
    address = f"/console/applications/{application.pk}/first-party/"
    assert browser.post(address, {"first_party": "1"}).status_code == 404
    assert not everywhere.filter(first_party=True).exists()


def test_the_owner_marks_it_in_the_console(owner_client: Http) -> None:
    session = owner_client.session
    session[AUTHENTICATED_AT] = int(time.time())
    session.save()
    assert 'name="first_party"' in text(owner_client.get("/console/applications/new/"))
    form = {"name": "KronFlow", "code": "kronflow", "resource": "", "first_party": "on"}
    owner_client.post("/console/applications/new/", form)
    application = Application.objects.across_organizations().get(code="kronflow")
    assert application.first_party
    address = f"/console/applications/{application.pk}/first-party/"
    owner_client.post(address, {"first_party": "0"})
    application.refresh_from_db()
    assert not application.first_party
    event = AuditEvent.objects.filter(action="application.updated").get()
    assert event.metadata == {"first_party": False}
