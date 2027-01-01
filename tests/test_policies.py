"""Políticas por organización (T5-05): solo restringen, y alcanzan a lo ya abierto."""

import time
from collections.abc import Iterator
from dataclasses import replace
from datetime import timedelta
from typing import Any

import pytest
from authenticator import enroll
from conftest import PASSWORD
from django.core.exceptions import PermissionDenied, ValidationError
from django.db import IntegrityError, transaction
from django.test import Client
from django.utils import timezone
from oauth2_provider.settings import oauth2_settings
from pytest_django import Settings
from relying import ISSUER, App, claims_of, params_of

from accounts.models import User
from accounts.sessions import AUTHENTICATED_AT, SECOND_FACTOR
from applications import services as apps
from audit.models import AuditEvent
from audit.services import CLI
from authorization import organizations as registry
from authorization import people
from authorization.models import RoleAssignment, Scope
from authorization.services import system_role
from capabilities import services as capabilities
from capabilities.catalog import CATALOG
from capabilities.catalog import SECOND_FACTOR as REQUIRED
from oidc.models import TokenOrganization
from organizations.models import Membership, Organization

pytestmark = pytest.mark.django_db
DAY = Organization.LoginAge.DAY


@pytest.fixture
def home(owner: User) -> Organization:
    return Organization.objects.get(is_default=True)


@pytest.fixture
def acme(owner: User, person: User) -> Organization:
    """Otra organización, con ``person`` de propietario."""
    acme = registry.create(owner, "Acme", "acme")
    registry.add_member(owner, acme, person.email)
    RoleAssignment.objects.create(
        user=person, role=system_role("org.owner"), scope=Scope.ORGANIZATION, organization=acme
    )
    return acme


@pytest.fixture
def app(owner: User, person: User, settings: Settings) -> Iterator[App]:
    settings.KRONIAM = replace(settings.KRONIAM, public_url=ISSUER)
    oauth2_settings.reload()
    home = Organization.objects.get(is_default=True)
    Membership.objects.across_organizations().get_or_create(
        user=person, organization=home, defaults={"status": Membership.Status.ACTIVE}
    )
    yield App.create(owner, person, resource="https://api.example.org/")
    oauth2_settings.reload()


def restrict(
    owner: User, organization: Organization, factor: bool = False, age: int | None = None
) -> None:
    registry.set_policies(owner, organization, factor, age)


def entered(client: Client, ago: timedelta = timedelta(), factor: bool = False) -> None:
    """La sesión, como si se hubiera entrado hace ``ago``."""
    session = client.session
    session[AUTHENTICATED_AT] = int(time.time() - ago.total_seconds())
    session[SECOND_FACTOR] = factor
    session.save()


def url(organization: Organization, rest: str = "") -> str:
    return f"/console/organizations/{organization.pk}/{rest}"


def asks_password(response: Any) -> bool:
    return "Confirma que eres tú" in response.content.decode()


# Quién las cambia


def test_only_its_owner_changes_them(owner: User, person: User, acme: Organization) -> None:
    restrict(person, acme, True, DAY)
    acme.refresh_from_db()
    assert (acme.requires_second_factor, acme.max_login_age) == (True, 24)
    event = AuditEvent.objects.get(action="organization.policies_changed")
    assert event.organization_id == acme.pk
    assert event.metadata == {"second_factor": True, "max_login_age": 24}
    restrict(person, acme, True, DAY)
    assert AuditEvent.objects.filter(action="organization.policies_changed").count() == 1

    # Ni en otra organización ni con el rol de administrador.
    with pytest.raises(PermissionDenied):
        restrict(person, Organization.objects.get(is_default=True), True)
    RoleAssignment.objects.in_organization(acme).filter(user=person).delete()
    people.assign_role(owner, person, "org.admin", organization=acme)
    with pytest.raises(PermissionDenied):
        restrict(person, acme)


@pytest.mark.parametrize("hours", [0, 1, 24 * 14, 30_000])
def test_a_longer_limit_than_the_instance_does_not_exist(
    owner: User, home: Organization, hours: int
) -> None:
    with pytest.raises(ValidationError):
        restrict(owner, home, age=hours)
    with pytest.raises(IntegrityError), transaction.atomic():
        Organization.objects.filter(pk=home.pk).update(max_login_age=hours)


def test_the_page_saves_both_and_asks_for_the_password(person: User, acme: Organization) -> None:
    http = Client()
    http.force_login(person)
    assert "No exige segundo factor" in http.get(url(acme)).content.decode()
    # Hace veinte minutos: ver no la pide, cambiar sí.
    entered(http, timedelta(minutes=20), factor=True)
    assert not asks_password(http.get(url(acme, "policies/")))
    data = {"second_factor": "on", "max_login_age": "8"}
    assert asks_password(http.post(url(acme, "policies/"), data))
    entered(http, factor=True)
    assert http.post(url(acme, "policies/"), {"max_login_age": "9"}).status_code == 200
    assert http.post(url(acme, "policies/"), data).status_code == 302
    page = http.get(url(acme)).content.decode()
    assert "Exige segundo factor" in page
    assert "pasados 8 horas" in page
    # Vacío lo quita todo.
    assert http.post(url(acme, "policies/"), {}).status_code == 302
    acme.refresh_from_db()
    assert (acme.requires_second_factor, acme.max_login_age) == (False, None)


# En la consola


def test_the_console_asks_for_the_second_factor(
    owner: User, person: User, acme: Organization
) -> None:
    http = Client()
    http.post("/login/", {"email": person.email, "password": PASSWORD})
    assert http.get(url(acme)).status_code == 200
    restrict(owner, acme, factor=True)
    # La sesión ya estaba abierta. También al enviar, que no hace nada.
    response = http.get(url(acme))
    assert response["Location"].startswith("/account/second-factor/?next=")
    assert http.post(url(acme, "groups/"), {"name": "Nuevo"}).status_code == 302
    assert "Nuevo" not in str(list(acme.groups.across_organizations().values_list("name")))
    # Lo demás de su cuenta sigue: solo lo exige esa organización.
    assert http.get("/account/").status_code == 200
    enroll(http)
    assert http.get(url(acme)).status_code == 200


def test_the_console_asks_again_when_the_login_is_old(
    owner: User, person: User, acme: Organization
) -> None:
    http = Client()
    http.force_login(person)
    entered(http, timedelta(hours=25))
    session = http.session
    session["console_seen_at"] = int(time.time())
    session.save()
    assert not asks_password(http.get(url(acme)))
    restrict(owner, acme, age=DAY)
    assert asks_password(http.get(url(acme)))
    http.post(url(acme), {"confirm_password": PASSWORD, "confirm_method": "GET"})
    assert not asks_password(http.get(url(acme)))


def test_who_may_not_see_it_learns_nothing(person: User, owner: User, home: Organization) -> None:
    restrict(owner, home, factor=True, age=DAY)
    http = Client()
    http.force_login(person)
    assert http.get(url(home)).status_code == 404


# En las aplicaciones


def test_entering_an_application_with_the_second_factor(
    app: App, owner: User, home: Organization
) -> None:
    app.decide()
    assert "code" in params_of(app.ask())
    restrict(owner, home, factor=True)
    assert app.ask()["Location"].startswith("/account/second-factor/?next=")
    assert app.decide()["Location"].startswith("/account/second-factor/?next=")
    assert params_of(app.ask(prompt="none"))["error"] == "login_required"
    entered(app.browser, factor=True)
    tokens = app.tokens()
    assert claims_of(tokens["id_token"])[1]["acr"] == "2"
    assert app.userinfo(tokens["access_token"]).status_code == 200


def test_entering_an_application_with_an_old_login(
    app: App, owner: User, home: Organization
) -> None:
    app.decide()
    restrict(owner, home, age=DAY)
    entered(app.browser, timedelta(hours=23))
    assert "code" in params_of(app.ask())
    entered(app.browser, timedelta(hours=25))
    assert params_of(app.ask(prompt="none"))["error"] == "login_required"
    assert asks_password(app.ask())
    # Se confirma en la misma dirección, y un permiso que se estaba dando continúa.
    page = app.decide()
    assert asks_password(page)
    form = {"decision": "allow", "confirm_password": PASSWORD, "confirm_method": "POST"}
    done = app.browser.post("/oauth/authorize", form, query_params=app.query())
    assert "code" in params_of(done)


def test_without_a_password_it_goes_back_to_the_provider(
    app: App, owner: User, person: User, home: Organization
) -> None:
    app.decide()
    restrict(owner, home, age=DAY)
    person.set_unusable_password()
    person.save()
    app.browser.force_login(person)
    entered(app.browser, timedelta(hours=25))
    assert app.ask()["Location"].startswith("/login/?next=")
    assert "_auth_user_id" not in app.browser.session


def test_open_tokens_stop_at_once_and_only_there(
    app: App, owner: User, person: User, home: Organization, acme: Organization
) -> None:
    apps.give(owner, app.client.application, acme)
    resource = "https://api.example.org/"
    mine = app.token(app.code_for(home, resource=resource)).json()
    theirs = app.token(app.code_for(acme, resource=resource)).json()
    late = app.code_for(home)
    assert app.introspect(mine["access_token"]).json()["active"] is True

    restrict(owner, home, factor=True)
    assert app.introspect(mine["access_token"]).json() == {"active": False}
    assert app.userinfo(mine["access_token"]).status_code == 401
    assert app.refresh(mine["refresh_token"]).json()["error"] == "invalid_grant"
    assert app.token(late).json()["error"] == "invalid_grant"
    assert app.introspect(theirs["access_token"]).json()["active"] is True
    assert app.refresh(theirs["refresh_token"]).status_code == 200


def test_renewing_does_not_make_the_login_newer(app: App, owner: User, home: Organization) -> None:
    restrict(owner, home, age=DAY)
    tokens = app.tokens()
    renewed = app.refresh(tokens["refresh_token"]).json()
    entries = TokenOrganization.objects.in_organization(home)
    assert entries.exclude(authenticated_at=None).count() == entries.count() > 2
    old = timezone.now() - timedelta(hours=25)
    entries.update(authenticated_at=old)
    assert app.userinfo(renewed["access_token"]).status_code == 401
    assert app.refresh(renewed["refresh_token"]).json()["error"] == "invalid_grant"


def test_an_api_can_ask_for_more_than_the_organization(app: App) -> None:
    """La introspección dice cuándo y cómo entró, también tras renovar (RFC 9470)."""
    resource = "https://api.example.org/"
    entered(app.browser, timedelta(hours=1), factor=True)
    tokens = app.tokens(resource=resource)
    asked = app.introspect(tokens["access_token"]).json()
    assert asked["acr"] == "2"
    assert asked["auth_time"] == pytest.approx(time.time() - 3600, abs=60)
    renewed = app.refresh(tokens["refresh_token"]).json()
    seen = app.introspect(renewed["access_token"]).json()
    assert (seen["acr"], seen["auth_time"]) == ("2", asked["auth_time"])


def test_what_was_issued_before_the_policies_existed(
    app: App, owner: User, home: Organization
) -> None:
    """No consta cómo se entró: sin políticas vale; con ellas, no."""
    token = app.tokens(resource="https://api.example.org/")["access_token"]
    TokenOrganization.objects.in_organization(home).update(
        authenticated_at=None, second_factor=False
    )
    assert app.userinfo(token).status_code == 200
    assert not {"auth_time", "acr"} & set(app.introspect(token).json())
    restrict(owner, home, age=Organization.LoginAge.WEEK)
    assert app.userinfo(token).status_code == 401


def test_they_never_relax_the_instance(app: App, owner: User, home: Organization) -> None:
    app.decide()
    capabilities.add(CATALOG[REQUIRED], CLI)
    capabilities.activate(CATALOG[REQUIRED], CLI)
    restrict(owner, home, factor=False, age=Organization.LoginAge.WEEK)
    assert app.ask()["Location"].startswith("/account/second-factor/?next=")
    entered(app.browser, timedelta(hours=1), factor=True)
    assert asks_password(app.ask(max_age="60"))
