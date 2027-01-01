"""Llevarse los datos propios y borrar la cuenta (T4-10)."""

import json
import time
from typing import Any

import pytest
from allauth.mfa.models import Authenticator
from allauth.socialaccount.models import SocialAccount
from conftest import PASSWORD
from django.test import Client
from oauth2_provider.models import AccessToken, IDToken, RefreshToken
from pytest_django import Settings
from relying import App

from accounts.models import User, UserSession
from accounts.sessions import AUTHENTICATED_AT
from applications import roles as app_roles
from applications.models import ApplicationRoleAssignment
from audit.models import AuditEvent
from authorization import groups, people
from authorization.models import GroupMember, RoleAssignment
from oidc.models import Consent
from organizations.models import Membership, Organization

pytestmark = pytest.mark.django_db
DATA = "/account/data/"


@pytest.fixture
def full(owner: User, person: User, issuer: None) -> App:
    """Eva con algo de cada cosa: aplicación, grupo, roles, cuenta externa y passkey."""
    organization = Organization.objects.get(is_default=True)
    Membership.objects.create(
        user=person, organization=organization, status=Membership.Status.ACTIVE
    )
    app = App.create(owner, person)
    app.tokens()
    application = app.client.application
    editor = app_roles.define(owner, application, "editor", "Editor")
    app_roles.grant(owner, editor, person, organization)
    group = groups.create(owner, organization, "Equipo")
    groups.add_member(owner, group, person)
    people.assign_role(owner, person, "org.admin", organization)
    SocialAccount.objects.create(
        user=person, provider="github", uid="42", extra_data={"label": "evita"}
    )
    Authenticator.objects.create(user=person, type="webauthn", data={"name": "Portátil"})
    return app


@pytest.fixture
def issuer(settings: Settings) -> Any:
    from dataclasses import replace

    from oauth2_provider.settings import oauth2_settings
    from relying import ISSUER

    settings.KRONIAM = replace(settings.KRONIAM, public_url=ISSUER)
    oauth2_settings.reload()
    yield
    oauth2_settings.reload()


def entered(email: str) -> Client:
    client = Client()
    client.post("/login/", {"email": email, "password": PASSWORD})
    return client


def test_everything_of_mine_and_nothing_of_others(full: App, person: User, owner: User) -> None:
    people.create(owner, "luis@x.org", "Luis")
    response = entered("eva@x.org").post(f"{DATA}download/")
    assert response["Content-Disposition"].startswith("attachment")
    assert "no-store" in response["Cache-Control"] or "private" in response["Cache-Control"]
    data = json.loads(response.content)
    assert data["account"]["id"] == str(person.pk)
    assert data["account"]["email"] == "eva@x.org"
    for name in (
        *("organizations", "groups", "roles", "application_roles", "sessions", "activity"),
        *("applications_with_permission", "external_accounts", "passkeys"),
    ):
        assert data[name], name
    text = response.content.decode()
    for foreign in (str(owner.pk), owner.email, "luis@x.org", "Luis"):
        assert foreign not in text
    person.refresh_from_db()
    assert person.password not in text


def test_what_i_did_to_others_does_not_say_to_whom(owner: User, person: User) -> None:
    people.suspend(owner, person)
    data = json.loads(entered("ana@x.org").post(f"{DATA}download/").content)
    (event,) = [e for e in data["activity"] if e["action"] == "user.suspended"]
    assert event == {
        "at": event["at"],
        "action": "user.suspended",
        "outcome": "success",
        "by_me": True,
        "by_my_agent": False,
        "about_me": False,
    }
    assert str(person.pk) not in json.dumps(data)


def test_both_ask_who_you_are(person: User) -> None:
    client = entered("eva@x.org")
    session = client.session
    session[AUTHENTICATED_AT] = int(time.time()) - 3600
    session.save()
    for method, url in (("get", DATA), ("post", f"{DATA}download/"), ("post", f"{DATA}delete/")):
        response = getattr(client, method)(url, {"confirmed": "1"} if method == "post" else None)
        assert "Confirma que eres tú" in response.content.decode(), url
    person.refresh_from_db()
    assert person.status == "active"


def test_deleting_leaves_only_an_identifier(full: App, person: User) -> None:
    client = entered("eva@x.org")
    access = full.tokens()["access_token"]
    assert "No se puede deshacer" in client.get(f"{DATA}delete/").content.decode()
    client.post(f"{DATA}delete/")
    assert User.objects.get(pk=person.pk).status == "active"

    assert "Cuenta borrada" in client.post(f"{DATA}delete/", {"confirmed": "1"}).content.decode()
    user = User.objects.get(pk=person.pk)
    assert (user.status, user.display_name) == ("deleted", "")
    assert user.email == f"{person.pk}@deleted.invalid"
    assert user.last_login is None
    for model in (UserSession, Consent, AccessToken, IDToken, SocialAccount, Authenticator):
        assert not model.objects.filter(user=user).exists(), model
    assert not RefreshToken.objects.filter(user=user, revoked=None).exists()
    for scoped in (RoleAssignment, GroupMember, ApplicationRoleAssignment):
        assert not scoped.objects.across_organizations().filter(user=user).exists(), scoped
    assert not full.introspect(access).json()["active"]
    assert client.get("/account/").status_code == 302
    assert not entered("eva@x.org").session.get("_auth_user_id")
    # Los hechos siguen, sin decir de quién.
    events = AuditEvent.objects.filter(subject_id=person.pk)
    assert events.filter(action="user.deleted", actor_id=person.pk).exists()
    everything = json.dumps(list(AuditEvent.objects.values()), default=str)
    assert "eva@x.org" not in everything
    assert "Eva" not in everything


def test_the_last_owner_stays(owner: User, person: User) -> None:
    client = entered("ana@x.org")
    response = client.post(f"{DATA}delete/", {"confirmed": "1"})
    assert response.status_code == 409
    assert "último propietario" in response.content.decode()
    owner.refresh_from_db()
    assert (owner.status, owner.email) == ("active", "ana@x.org")
    people.assign_role(owner, person, "platform.owner")
    assert client.post(f"{DATA}delete/", {"confirmed": "1"}).status_code == 200


def test_a_deletion_by_an_owner_forgets_the_same(full: App, owner: User, person: User) -> None:
    people.delete(owner, person)
    assert not Consent.objects.filter(user=person).exists()
    assert not GroupMember.objects.across_organizations().filter(user=person).exists()
    assert not (
        ApplicationRoleAssignment.objects.across_organizations().filter(user=person).exists()
    )
