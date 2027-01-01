"""Varias organizaciones: crearlas, suspenderlas, delegar su administración y los grupos."""

import re
from collections.abc import Iterator
from dataclasses import replace
from importlib import import_module

import pytest
from conftest import PASSWORD
from django.core.exceptions import PermissionDenied, ValidationError
from django.db import connection
from django.test import Client
from django.test.utils import CaptureQueriesContext
from oauth2_provider.settings import oauth2_settings
from pytest_django import Settings
from relying import ISSUER, App, claims_of, params_of

from accounts.models import User
from applications import roles as app_roles
from applications.models import Application
from applications.services import can_enter, give, withdraw
from audit.models import AuditEvent
from authorization import groups
from authorization import organizations as registry
from authorization.catalog import Permission
from authorization.models import RoleAssignment
from authorization.people import (
    BeyondRoleError,
    LastOrganizationOwnerError,
    NotMemberError,
    OwnAccountError,
    assign_role,
    revoke_role,
)
from authorization.services import is_allowed
from oidc.models import TokenOrganization
from organizations.models import Membership, Organization


@pytest.fixture
def acme(owner: User) -> Organization:
    return registry.create(owner, "Acme", "acme")


@pytest.fixture
def boss(owner: User, acme: Organization) -> User:
    """Propietaria de Acme, sin nada en la plataforma."""
    person, _, _ = registry.add_member(owner, acme, "bea@x.org", "Bea")
    person.set_password(PASSWORD)
    person.status = User.Status.ACTIVE
    person.save()
    assign_role(owner, person, "org.owner", acme)
    return person


def _member(actor: User, organization: Organization, email: str) -> User:
    person, _, _ = registry.add_member(actor, organization, email)
    person.status = User.Status.ACTIVE
    person.save(update_fields=["status"])
    return person


# T5-01


def test_creating_an_organization_moves_no_rows(owner: User) -> None:
    home = Organization.objects.get(is_default=True)
    before = Membership.objects.in_organization(home).count()

    with CaptureQueriesContext(connection) as queries:
        created = registry.create(owner, "Acme", "acme")

    changes = [q["sql"] for q in queries if q["sql"].lstrip().upper().startswith("UPDATE")]
    assert changes == []
    assert Membership.objects.in_organization(home).count() == before
    assert not Membership.objects.in_organization(created).exists()
    assert AuditEvent.objects.filter(action="organization.created").count() == 1


def test_the_slug_is_unique(owner: User, acme: Organization) -> None:
    with pytest.raises(ValidationError):
        registry.create(owner, "Otra Acme", "acme")


@pytest.fixture
def issuer(settings: Settings) -> Iterator[None]:
    settings.KRONIAM = replace(settings.KRONIAM, public_url=ISSUER)
    oauth2_settings.reload()
    yield
    oauth2_settings.reload()


@pytest.mark.usefixtures("issuer")
def test_suspending_cuts_access(owner: User, acme: Organization, boss: User) -> None:
    worker = _member(boss, acme, "eva@x.org")
    team = groups.create(boss, acme, "Equipo")
    groups.add_member(boss, team, worker)
    groups.grant(boss, team, "org.admin")
    app = App.create(owner, worker)
    application = app.client.application
    give(owner, application, acme)
    Membership.objects.across_organizations().filter(
        user=worker, organization__is_default=True
    ).delete()
    editor = app_roles.define(owner, application, "editor", "Editor")
    app_roles.grant_to_group(boss, editor, team)
    token = app.tokens()["access_token"]
    assert can_enter(worker, application)
    assert is_allowed(boss, Permission.MEMBERS_MANAGE, acme)
    assert app_roles.codes(worker, application, acme) == ["editor"]

    registry.set_status(owner, acme, active=False)

    assert not is_allowed(boss, Permission.MEMBERS_MANAGE, acme)
    assert not is_allowed(worker, Permission.MEMBERS_MANAGE, acme)
    assert not can_enter(worker, application)
    assert app_roles.codes(worker, application, acme) == []
    assert app.introspect(token).json() == {"active": False}
    assert app.userinfo(token).status_code == 401

    registry.set_status(owner, acme, active=True)
    assert is_allowed(boss, Permission.MEMBERS_MANAGE, acme)


def test_the_default_organization_is_not_suspended(owner: User) -> None:
    home = Organization.objects.get(is_default=True)
    with pytest.raises(registry.DefaultOrganizationError):
        registry.set_status(owner, home, active=False)


def test_the_selector_only_offers_your_organizations(
    client: Client, owner: User, acme: Organization, boss: User
) -> None:
    other = registry.create(owner, "Otra", "otra")
    client.force_login(boss)

    assert list(registry.visible(boss)) == [acme]
    page = client.get(f"/console/organizations/{acme.pk}/").content.decode()
    assert "Otra" not in page
    assert client.post("/console/organization/", {"organization": str(other.pk)}).status_code == 404
    client.post("/console/organization/", {"organization": str(acme.pk)})
    assert client.session["console_organization"] == str(acme.pk)


def test_applications_follow_the_selected_organization(
    owner_client: Client, owner: User, acme: Organization
) -> None:
    App.create(owner, owner, code="casa")
    owner_client.post("/console/organization/", {"organization": str(acme.pk)})

    page = owner_client.get("/console/applications/").content.decode()

    assert "Casa" not in page
    owner_client.post("/console/applications/new/", {"code": "nueva", "name": "Nueva"})
    created = Application.objects.in_organization(acme).get(code="nueva")
    assert created.organization == acme


# T5-03


def test_leaving_a_group_removes_the_permission_at_once(acme: Organization, boss: User) -> None:
    worker = _member(boss, acme, "eva@x.org")
    team = groups.create(boss, acme, "Equipo")
    groups.grant(boss, team, "org.admin")
    groups.add_member(boss, team, worker)
    assert is_allowed(worker, Permission.MEMBERS_MANAGE, acme)

    groups.remove_member(boss, team, worker)

    assert not is_allowed(worker, Permission.MEMBERS_MANAGE, acme)


def test_a_group_role_of_an_application_ends_with_the_group(
    owner: User, acme: Organization, boss: User
) -> None:
    worker = _member(boss, acme, "eva@x.org")
    application = App.create(owner, worker).client.application
    give(owner, application, acme)
    editor = app_roles.define(owner, application, "editor", "Editor")
    team = groups.create(boss, acme, "Equipo")
    groups.add_member(boss, team, worker)
    app_roles.grant_to_group(boss, editor, team)
    assert app_roles.codes(worker, application, acme) == ["editor"]

    groups.remove_member(boss, team, worker)
    assert app_roles.codes(worker, application, acme) == []

    groups.add_member(boss, team, worker)
    app_roles.revoke_from_group(boss, editor, team)
    assert app_roles.codes(worker, application, acme) == []


def test_only_active_members_join_a_group(owner: User, acme: Organization, boss: User) -> None:
    team = groups.create(boss, acme, "Equipo")
    outsider = User.objects.create_user("zoe@x.org", status=User.Status.ACTIVE)
    with pytest.raises(NotMemberError):
        groups.add_member(boss, team, outsider)
    worker = _member(boss, acme, "eva@x.org")
    groups.add_member(boss, team, worker)
    groups.grant(boss, team, "org.admin")
    registry.set_member_status(boss, acme, worker, active=False)
    assert not is_allowed(worker, Permission.MEMBERS_MANAGE, acme)


def test_group_names_do_not_repeat(acme: Organization, boss: User) -> None:
    groups.create(boss, acme, "Equipo")
    with pytest.raises(ValidationError):
        groups.create(boss, acme, "equipo")


# T5-04


def test_an_organization_admin_does_not_reach_the_platform(
    client: Client, owner: User, acme: Organization, boss: User
) -> None:
    for permission in Permission:
        assert not is_allowed(boss, permission)
    with pytest.raises(PermissionDenied):
        assign_role(boss, boss, "platform.owner")
    with pytest.raises(PermissionDenied):
        registry.create(boss, "Mía", "mia")
    client.force_login(boss)
    for path in ("/console/", "/console/people/", "/console/audit/", "/console/organizations/new/"):
        assert client.get(path).status_code == 404, path
    assert client.get("/").headers["Location"] == "/console/organizations/"


def test_an_organization_admin_does_not_reach_another(
    client: Client, owner: User, acme: Organization, boss: User
) -> None:
    other = registry.create(owner, "Otra", "otra")
    stranger = _member(owner, other, "olga@x.org")
    team = groups.create(owner, other, "Ajeno")

    for permission in Permission:
        assert not is_allowed(boss, permission, other)
    with pytest.raises(PermissionDenied):
        registry.add_member(boss, other, "x@x.org")
    with pytest.raises(PermissionDenied):
        assign_role(boss, stranger, "org.admin", other)
    with pytest.raises(PermissionDenied):
        groups.add_member(boss, team, stranger)
    client.force_login(boss)
    base = f"/console/organizations/{other.pk}/"
    for path in (base, f"{base}groups/{team.pk}/"):
        assert client.get(path).status_code == 404
    # Ni con la ruta de su organización alcanza un grupo ajeno.
    assert client.get(f"/console/organizations/{acme.pk}/groups/{team.pk}/").status_code == 404


def test_the_last_organization_owner_is_protected(
    owner: User, acme: Organization, boss: User
) -> None:
    owned = RoleAssignment.objects.in_organization(acme).get(user=boss, role__code="org.owner")

    with pytest.raises(LastOrganizationOwnerError):
        revoke_role(owner, boss, owned.pk)
    with pytest.raises(LastOrganizationOwnerError):
        registry.remove_member(owner, acme, boss)
    with pytest.raises(LastOrganizationOwnerError):
        registry.set_member_status(owner, acme, boss, active=False)
    with pytest.raises(OwnAccountError):
        registry.remove_member(boss, acme, boss)

    # Con otra propietaria, por un grupo, ya puede irse.
    other = _member(boss, acme, "eva@x.org")
    team = groups.create(boss, acme, "Dirección")
    groups.grant(boss, team, "org.owner")
    groups.add_member(boss, team, other)
    registry.remove_member(owner, acme, boss)
    assert not is_allowed(boss, Permission.MEMBERS_READ, acme)
    # Y entonces la del grupo es la última.
    with pytest.raises(LastOrganizationOwnerError):
        groups.remove_member(owner, team, other)
    with pytest.raises(LastOrganizationOwnerError):
        groups.revoke(owner, team, "org.owner")


def test_an_admin_does_not_make_owners(acme: Organization, boss: User) -> None:
    admin = _member(boss, acme, "eva@x.org")
    assign_role(boss, admin, "org.admin", acme)
    target = _member(boss, acme, "olga@x.org")

    with pytest.raises(PermissionDenied):
        assign_role(admin, target, "org.owner", acme)
    team = groups.create(admin, acme, "Equipo")
    with pytest.raises(PermissionDenied):
        groups.grant(admin, team, "org.owner")


def test_an_admin_does_not_go_around_it_with_a_group(acme: Organization, boss: User) -> None:
    """Entrar en un grupo que administra la organización es recibir su rol."""
    admin, target = _member(boss, acme, "eva@x.org"), _member(boss, acme, "olga@x.org")
    assign_role(boss, admin, "org.admin", acme)
    heads = groups.create(boss, acme, "Dirección")
    groups.grant(boss, heads, "org.owner")
    groups.add_member(boss, heads, target)

    with pytest.raises(BeyondRoleError):
        groups.add_member(admin, heads, admin)
    with pytest.raises(BeyondRoleError):
        groups.remove_member(admin, heads, target)
    with pytest.raises(BeyondRoleError):
        groups.delete(admin, heads)

    assert not is_allowed(admin, Permission.ROLES_ASSIGN, acme)
    assert is_allowed(target, Permission.ROLES_ASSIGN, acme)
    # Los grupos que no administran KronIAM siguen siendo suyos.
    team = groups.create(admin, acme, "Equipo")
    groups.add_member(admin, team, target)
    groups.remove_member(admin, team, target)
    groups.delete(admin, team)


def test_an_admin_does_not_push_out_who_has_a_role_they_can_not_give(
    acme: Organization, boss: User
) -> None:
    admin, by_group = _member(boss, acme, "eva@x.org"), _member(boss, acme, "olga@x.org")
    assign_role(boss, admin, "org.admin", acme)
    heads = groups.create(boss, acme, "Dirección")
    groups.grant(boss, heads, "org.owner")
    groups.add_member(boss, heads, by_group)

    # Ninguna de las dos es la última: lo que lo impide es el rol.
    for person in (boss, by_group):
        with pytest.raises(BeyondRoleError):
            registry.set_member_status(admin, acme, person, active=False)
        with pytest.raises(BeyondRoleError):
            registry.remove_member(admin, acme, person)
    registry.set_member_status(boss, acme, by_group, active=False)
    # Tampoco se lo devuelve.
    with pytest.raises(BeyondRoleError):
        registry.set_member_status(admin, acme, by_group, active=True)
    plain = _member(admin, acme, "luis@x.org")
    registry.set_member_status(admin, acme, plain, active=False)
    registry.remove_member(admin, acme, plain)


def test_the_console_runs_an_organization_with_the_keyboard_paths(
    client: Client, owner: User, acme: Organization, boss: User
) -> None:
    client.force_login(boss)
    base = f"/console/organizations/{acme.pk}/"

    page = client.post(f"{base}members/new/", {"email": "eva@x.org", "display_name": "Eva"})
    assert page.status_code == 200
    assert "/recover/" in page.content.decode()
    eva = User.objects.get(email="eva@x.org")
    created = client.post(f"{base}groups/", {"name": "Soporte"})
    team = groups.listing(boss, acme).get(name="Soporte")
    assert created.headers["Location"] == f"{base}groups/{team.pk}/"
    client.post(f"{base}groups/{team.pk}/members/", {"choice": str(eva.pk)})
    assert groups.members(boss, team).filter(user=eva).exists()
    detail = client.get(f"{base}groups/{team.pk}/").content.decode()
    assert "eva@x.org" in detail

    # Lo irreversible no ocurre sin confirmarlo.
    delete, remove = f"{base}groups/{team.pk}/delete/", f"{base}members/{eva.pk}/remove/"
    assert "No se puede deshacer" in client.post(delete).content.decode()
    assert "eva@x.org pierde" in client.post(remove).content.decode()
    assert groups.members(boss, team).filter(user=eva).exists()
    assert client.post(delete, {"confirmed": "1"}).status_code == 302
    assert not groups.listing(boss, acme).filter(name="Soporte").exists()
    client.post(remove, {"confirmed": "1"})
    assert not registry.members(boss, acme).filter(user=eva).exists()


def test_the_navigation_shows_only_what_is_allowed(client: Client, owner: User, boss: User) -> None:
    def sections(user: User) -> list[str]:
        client.force_login(user)
        page = client.get("/console/applications/").content.decode()
        nav = page.split('aria-label="Consola">')[1].split("</nav>")[0]
        assert nav.count("aria-current") == 1
        assert '<a href="/console/applications/" aria-current="page">' in nav
        return re.findall(r">([^<>]+)</a>", nav)

    every = ["Inicio", "Organizaciones", "Aplicaciones", "Personas", "Auditoría"]
    every += ["Capacidades", "Sistema"]
    assert sections(owner) == every
    assert sections(boss) == ["Organizaciones", "Aplicaciones"]


def test_the_selector_forgets_an_organization_you_left(
    client: Client, owner: User, acme: Organization, boss: User
) -> None:
    other = registry.create(owner, "Otra", "otra")
    _member(owner, other, "bea@x.org")
    assign_role(owner, boss, "org.admin", other)
    client.force_login(boss)
    client.post("/console/organization/", {"organization": str(other.pk)})

    registry.remove_member(owner, other, boss)

    assert client.get("/console/organizations/").status_code == 200
    assert client.get("/console/applications/").status_code == 200


# T5-07


@pytest.fixture
def two(owner: User, acme: Organization) -> tuple[App, Organization, Organization]:
    """Una persona que puede usar la aplicación por la organización por defecto y por Acme."""
    worker = _member(owner, acme, "eva@x.org")
    home = Organization.objects.get(is_default=True)
    Membership.objects.create(user=worker, organization=home, status=Membership.Status.ACTIVE)
    app = App.create(owner, worker)
    give(owner, app.client.application, acme)
    return app, home, acme


@pytest.mark.usefixtures("issuer")
def test_with_several_the_person_chooses(two: tuple[App, Organization, Organization]) -> None:
    app, home, acme = two
    page = app.ask().content.decode()
    for part in ("Entrar como miembro de", "Acme", home.name):
        assert part in page

    # Sin elegir, o eligiendo una que no sirve, no hay código.
    stranger = Organization.objects.create(name="Ajena", slug="ajena")
    for choice in (None, stranger.pk, "no-es-un-uuid"):
        response = app.decide(organization=choice)
        assert response.status_code == 200
        assert "Entrar como miembro de" in response.content.decode()

    token = app.token(params_of(app.decide(organization=acme.pk))["code"]).json()

    assert claims_of(token["id_token"])[1]["organization"] == str(acme.pk)
    assert app.userinfo(token["access_token"]).json()["organization"] == str(acme.pk)
    entered = AuditEvent.objects.get(action="application.entered")
    assert entered.metadata["organization"] == str(acme.pk)
    # La próxima vez no pregunta: usa la recordada.
    assert params_of(app.ask())["code"]


@pytest.mark.usefixtures("issuer")
def test_the_roles_are_those_of_the_chosen_one(
    owner: User, two: tuple[App, Organization, Organization]
) -> None:
    app, home, acme = two
    application = app.client.application
    editor = app_roles.define(owner, application, "editor", "Editor")
    app_roles.grant(owner, editor, app.user, acme)
    resource = "https://notas.example.org/api"
    application.resource = resource
    application.save(update_fields=["resource"])

    in_acme = app.token(app.code_for(acme, resource=resource)).json()["access_token"]
    at_home = app.token(app.code_for(home, prompt="consent", resource=resource)).json()

    answer = app.introspect(in_acme).json()
    assert (answer["organization"], answer["roles"]) == (str(acme.pk), ["editor"])
    answer = app.introspect(at_home["access_token"]).json()
    assert (answer["organization"], answer["roles"]) == (str(home.pk), [])


@pytest.mark.usefixtures("issuer")
@pytest.mark.parametrize("leave", ["suspend", "remove", "organization", "disable"])
def test_leaving_the_chosen_one_ends_its_tokens(
    owner: User, two: tuple[App, Organization, Organization], leave: str
) -> None:
    app, home, acme = two
    resource = "https://notas.example.org/api"
    app.client.application.resource = resource
    app.client.application.save(update_fields=["resource"])
    data = app.token(app.code_for(acme, resource=resource)).json()
    kept = app.token(app.code_for(home, prompt="consent", resource=resource)).json()
    assert app.introspect(data["access_token"]).json()["active"]

    if leave == "suspend":
        registry.set_member_status(owner, acme, app.user, active=False)
    elif leave == "remove":
        registry.remove_member(owner, acme, app.user)
    elif leave == "organization":
        registry.set_status(owner, acme, active=False)
    else:
        withdraw(owner, app.client.application, acme)

    assert app.introspect(data["access_token"]).json() == {"active": False}
    assert app.userinfo(data["access_token"]).status_code == 401
    assert app.refresh(data["refresh_token"]).status_code == 400
    # Lo de la otra organización sigue valiendo: sigue siendo miembro.
    assert app.introspect(kept["access_token"]).json()["active"]
    assert app.refresh(kept["refresh_token"]).status_code == 200


@pytest.mark.usefixtures("issuer")
def test_a_refresh_keeps_the_organization(two: tuple[App, Organization, Organization]) -> None:
    app, _, acme = two
    first = app.token(app.code_for(acme)).json()

    renewed = app.refresh(first["refresh_token"]).json()

    assert app.userinfo(renewed["access_token"]).json()["organization"] == str(acme.pk)


@pytest.mark.usefixtures("issuer")
def test_silent_with_several_and_none_remembered_asks(
    two: tuple[App, Organization, Organization],
) -> None:
    app, _, _ = two
    assert params_of(app.ask(prompt="none"))["error"] == "consent_required"


@pytest.mark.usefixtures("issuer")
def test_tokens_from_before_get_the_old_organization(owner: User) -> None:
    """La migración une lo ya emitido a la organización que se usaba entonces."""
    from django.apps import apps

    link = import_module("oidc.migrations.0003_token_organization").link_existing
    resource = "https://notas.example.org/api"
    app = App.create(owner, owner, resource=resource)
    data = app.token(app.code(resource=resource)).json()
    TokenOrganization.objects.across_organizations().all().delete()
    assert app.introspect(data["access_token"]).json() == {"active": False}

    link(apps, None)

    home = Organization.objects.get(is_default=True)
    assert app.introspect(data["access_token"]).json()["organization"] == str(home.pk)
    assert app.refresh(data["refresh_token"]).status_code == 200
