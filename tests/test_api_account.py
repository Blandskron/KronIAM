"""La cuenta propia desde un front: datos, sesiones, correo, permisos dados y baja."""

import json

import pytest
from allauth.socialaccount.models import SocialAccount
from authenticator import code, forget_uses
from conftest import PASSWORD
from django.test import Client
from front import Front
from passkey_device import Device
from pytest_django import Settings
from relying import App
from smtp_box import Mailbox
from test_email_access import BROWSER, NEW, ORIGIN, box, link, turn_on

from account_portal.personal_data import export
from accounts.models import User
from accounts.sessions import AUTHENTICATED_AT
from applications import permissions, roles
from applications.models import Application
from applications.services import register, set_active
from audit.models import AuditEvent
from authorization import groups
from authorization import organizations as registry
from capabilities.catalog import PASSKEYS
from oidc.models import Consent
from organizations.models import Membership, Organization

__all__ = ["box"]
pytestmark = pytest.mark.django_db


@pytest.fixture(autouse=True)
def trusted(settings: Settings) -> None:
    settings.CSRF_TRUSTED_ORIGINS = [ORIGIN]


@pytest.fixture
def eva(person: User) -> Front:
    return Front(person)


@pytest.fixture
def home(owner: User) -> Organization:
    return Organization.objects.get(is_default=True)


def actions(user: User) -> set[str]:
    return set(AuditEvent.objects.filter(subject_id=user.pk).values_list("action", flat=True))


# Datos


def test_name(eva: Front, person: User) -> None:
    assert eva.patch("me/", {"display_name": "  Eva  "})["display_name"] == "Eva"
    assert eva.get("me/")["display_name"] == "Eva"
    # Solo eso: ni el correo ni nada más se cambia aquí.
    for body in ({"display_name": "E", "email": "otra@x.org"}, {"status": "active"}, {}):
        eva.patch("me/", body, status=400)
    person.refresh_from_db()
    assert (person.display_name, person.email) == ("Eva", "eva@x.org")


def test_organizations_are_the_ones_that_can_be_used(eva: Front, owner: User, person: User) -> None:
    acme, beta, gone = (
        registry.create(owner, name, name.lower()) for name in ("Acme", "Beta", "X")
    )
    for organization in (acme, beta, gone):
        registry.add_member(owner, organization, person.email)
    registry.set_member_status(owner, beta, person, active=False)
    registry.set_status(owner, gone, active=False)
    assert [o["slug"] for o in eva.get("me/")["organizations"]] == ["acme"]


def test_everything_stored_can_be_taken_away(eva: Front, person: User) -> None:
    found = eva.get("me/data/")
    assert set(found) == set(export(person))
    assert found["account"]["email"] == "eva@x.org"
    assert len(found["sessions"]) == 1
    assert "argon2" not in json.dumps(found)


# Lo que puede en una aplicación


@pytest.fixture
def shop(owner: User, home: Organization, person: User) -> Application:
    Membership.objects.create(user=person, organization=home, status=Membership.Status.ACTIVE)
    shop = register(owner, home, "tienda", "Tienda")
    for name in ("leer", "crear", "borrar"):
        permissions.define(owner, shop, f"facturas:{name}", name.title())
    for name, given in {"lector": ["leer"], "contable": ["leer", "crear"]}.items():
        role = roles.define(owner, shop, name, name.title())
        permissions.assign(owner, role, [f"facturas:{one}" for one in given])
    return shop


def test_my_access_adds_own_roles_and_those_of_groups(
    eva: Front, owner: User, person: User, home: Organization, shop: Application
) -> None:
    path = "me/access/?application=tienda"
    nothing = eva.get(path)
    assert (nothing["organization"]["slug"], nothing["roles"]) == (home.slug, [])

    reader, accountant = roles.listing(owner, shop)[::-1]
    roles.grant(owner, reader, person, home)
    assert eva.get(path)["permissions"] == ["facturas:leer"]
    team = groups.create(owner, home, "Contabilidad")
    groups.add_member(owner, team, person)
    roles.grant_to_group(owner, accountant, team)

    found = eva.get(path)
    assert found["roles"] == ["contable", "lector"]
    assert found["permissions"] == ["facturas:crear", "facturas:leer"]
    # Se lee cada vez: nada queda en el token ni en la sesión.
    groups.remove_member(owner, team, person)
    permissions.assign(owner, reader, [])
    assert eva.get(path)["permissions"] == []


def test_a_server_behind_the_front_asks_with_the_cookie_it_receives(
    eva: Front, person: User, shop: Application, settings: Settings
) -> None:
    """Llama por la red privada: con el nombre público, y sin navegador, origen ni CSRF."""
    settings.ALLOWED_HOSTS = ["app.example.org"]
    path = "/api/v1/me/access/?application=tienda"
    cookie = f"kroniam_session={eva.http.cookies['kroniam_session'].value}"
    headers = {"Host": "app.example.org", "Cookie": cookie}
    found = Client().get(path, headers=headers)
    assert found.status_code == 200, found.content
    assert (found.json()["sub"], found.json()["application"]) == (str(person.pk), "tienda")
    assert Client().get(path, headers={"Host": "app.example.org"}).status_code == 401
    assert Client().get(path, headers=headers | {"Host": "kroniam:8000"}).status_code == 400


def test_my_access_does_not_say_what_else_exists(
    eva: Front, owner: User, home: Organization, shop: Application
) -> None:
    beta = registry.create(owner, "Beta", "beta")
    register(owner, beta, "ajena", "Ajena")
    for query in (
        "application=ajena",
        "application=no-existe",
        "application=a%00b",
        f"application=tienda&organization_id={beta.pk}",
    ):
        status = 400 if "%00" in query else 404
        eva.refused("get", f"me/access/?{query}", status=status)
    assert set(eva.get("me/access/", status=400)["fields"]) == {"application"}
    set_active(owner, shop, False)
    eva.refused("get", "me/access/?application=tienda", status=404)


def test_my_access_follows_the_policies_of_the_organization(
    eva: Front, owner: User, home: Organization, shop: Application
) -> None:
    path = "me/access/?application=tienda"
    registry.set_policies(owner, home, second_factor=False, max_login_age=8)
    assert eva.get(path)["application"] == "tienda"
    _entered(eva, 9 * 60 * 60)
    assert eva.refused("get", path, status=403) == "confirmation_required"
    eva.post("auth/confirm/", {"password": PASSWORD})
    assert eva.get(path)["application"] == "tienda"
    registry.set_policies(owner, home, second_factor=True, max_login_age=None)
    assert eva.refused("get", path, status=403) == "second_factor_required"


# Contraseña y sesiones


def test_changing_the_password_closes_everything_else(eva: Front, person: User) -> None:
    other = Front(person)
    before = eva.get("auth/")["csrf_token"]
    wrong = {"current_password": "otra que no es la suya", "new_password": NEW}
    assert eva.refused("put", "me/password/", wrong, status=403) == "wrong_password"
    weak = {"current_password": PASSWORD, "new_password": "corta"}
    assert set(eva.put("me/password/", weak, status=400)["fields"]) == {"new_password"}

    done = eva.put("me/password/", {"current_password": PASSWORD, "new_password": NEW}, status=200)

    assert done["status"] == "authenticated"
    assert done["csrf_token"] != before
    assert eva.get("me/")["email"] == "eva@x.org"
    assert other.refused("get", "me/", status=401) == "not_authenticated"
    Front().post("auth/login/", {"email": "eva@x.org", "password": NEW})


def test_sessions(eva: Front, person: User, owner: User) -> None:
    phone, laptop, hers = Front(person), Front(person), Front(owner)
    rows = eva.get("me/sessions/")["results"]
    assert len(rows) == 3
    (own,) = [row for row in rows if row["current"]]
    other = next(row for row in phone.get("me/sessions/")["results"] if row["current"])

    eva.delete(f"me/sessions/{other['id']}/")
    phone.refused("get", "me/", status=401)
    # Ni la propia, ni la de otra persona, y no dice cuál es cuál.
    (foreign,) = hers.get("me/sessions/")["results"]
    for one in (own, foreign):
        eva.delete(f"me/sessions/{one['id']}/")
    assert hers.get("me/")["email"] == "ana@x.org"
    eva.delete("me/sessions/")
    laptop.refused("get", "me/", status=401)
    assert len(eva.get("me/sessions/")["results"]) == 1


# Segundo factor y passkeys


def test_recovery_codes_and_removing_the_second_factor(eva: Front, person: User) -> None:
    codes = "me/second-factor/recovery-codes/"
    assert eva.refused("post", codes, status=409) == "no_second_factor"
    secret = eva.post("me/second-factor/setup/")["secret"]
    first = eva.post("me/second-factor/enable/", {"code": code(secret)})["recovery_codes"]
    second = eva.post(codes)["recovery_codes"]
    assert set(first).isdisjoint(second)
    _entered(eva, 11 * 60)
    for method, path in (("post", codes), ("delete", "me/second-factor/")):
        assert eva.refused(method, path, status=403) == "confirmation_required"
    forget_uses(person)
    eva.post("auth/confirm/", {"password": PASSWORD, "code": code(secret)})
    eva.delete("me/second-factor/")
    assert eva.get("me/")["second_factor"] is False
    eva.delete("me/second-factor/")
    assert {"second_factor.enabled", "second_factor.removed"} <= actions(person)


def test_the_last_way_in_is_kept(box: Mailbox, person: User) -> None:
    turn_on(PASSKEYS)
    eva = Front(person, **BROWSER, HTTP_ORIGIN=ORIGIN)
    options = json.dumps(eva.post("me/passkeys/options/")["options"])
    credential = json.loads(Device(ORIGIN, "id.example.org").create(options))
    eva.post("me/passkeys/", {"credential": credential, "name": "Portátil"}, status=204)
    (mine,) = eva.get("me/passkeys/")["results"]
    SocialAccount.objects.create(user=person, provider="google", uid="1", extra_data={})
    linked = [row for row in eva.get("me/providers/")["results"] if row["linked"]]
    assert [(row["code"], row["available"]) for row in linked] == [("google", False)]

    eva.delete("me/providers/google/")
    assert eva.get("me/providers/")["results"] == []
    assert eva.refused("delete", "me/providers/no-existe/", status=404) == "not_found"
    person.set_unusable_password()
    person.save()
    # Sin contraseña que confirmar no se retira nada: hay que fijarla antes.
    eva = Front(person, **BROWSER, HTTP_ORIGIN=ORIGIN)
    _entered(eva, 11 * 60)
    path = f"me/passkeys/{mine['id']}/"
    assert eva.refused("delete", path, status=403) == "password_required"
    assert eva.refused("get", "me/data/", status=403) == "login_required"


def _entered(front: Front, seconds_ago: int) -> None:
    session = front.http.session
    session[AUTHENTICATED_AT] -= seconds_ago
    session.save()


# Correo


def test_verifying_and_changing_the_address(box: Mailbox, person: User) -> None:
    eva = Front(person, **BROWSER, HTTP_ORIGIN=ORIGIN)
    eva.post("me/email/verification/", status=202)
    token = link(box, "/account/email/").split("/")[3]
    eva.post("me/email/verification/finish/", {"token": token}, status=204)
    assert eva.get("me/")["email_verified"] is True
    used = {"token": token}
    path = "me/email/verification/finish/"
    assert eva.refused("post", path, used, status=400) == "invalid_link"

    eva.post("me/email/change/", {"email": "Eva.Nueva@x.org"}, status=202)
    token = link(box, "/account/email/change/").split("/")[4]
    # El enlace es de su cuenta: a otra persona no le sirve.
    ana = Front(User.objects.get(email="ana@x.org"), **BROWSER, HTTP_ORIGIN=ORIGIN)
    path = "me/email/change/finish/"
    assert ana.refused("post", path, {"token": token}, status=400) == "invalid_link"
    eva.post(path, {"token": token}, status=204)
    assert eva.get("me/")["email"] == "eva.nueva@x.org"
    # A la dirección de antes se le avisa.
    assert "eva@x.org" in [recipient for recipient, _ in box.messages]


def test_without_mail_there_is_nothing_to_ask(eva: Front) -> None:
    for path, body in (
        ("verification/", None),
        ("verification/finish/", {"token": "x"}),
        ("change/", {"email": "otra@x.org"}),
        ("change/finish/", {"token": "x"}),
    ):
        assert eva.refused("post", f"me/email/{path}", body, status=404) == "not_found"


# Permisos dados y baja


def test_consents(eva: Front, owner: User, person: User) -> None:
    app = App.create(owner, person)
    Consent.objects.create(user=person, client=app.client, scope="openid email")
    (given,) = eva.get("me/consents/")["results"]
    assert (given["application"], given["scopes"]) == ("Notas", ["email", "openid"])
    # El de otra persona no se toca, y no se dice que existe.
    Front(owner).delete(f"me/consents/{given['id']}/")
    assert len(eva.get("me/consents/")["results"]) == 1
    eva.delete(f"me/consents/{given['id']}/")
    assert eva.get("me/consents/")["results"] == []


def test_leaving_for_good(eva: Front, person: User, owner: User) -> None:
    _entered(eva, 11 * 60)
    assert eva.refused("delete", "me/", status=403) == "confirmation_required"
    eva.post("auth/confirm/", {"password": PASSWORD})
    eva.delete("me/")
    assert eva.refused("get", "me/", status=401) == "not_authenticated"
    person.refresh_from_db()
    assert person.status == User.Status.DELETED
    # Quien quedaría al frente de nada no puede.
    assert Front(owner).refused("delete", "me/", status=409) == "last_owner"
