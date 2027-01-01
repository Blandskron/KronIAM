"""Administrar desde un front: personas, organizaciones, grupos, aplicaciones y permisos."""

import json
from dataclasses import replace
from datetime import timedelta
from importlib.metadata import version
from typing import Any

import pytest
from allauth.socialaccount.models import SocialAccount
from conftest import PASSWORD
from django.utils import timezone
from front import Front
from oauth2_provider.settings import oauth2_settings
from pytest_django import Settings
from relying import CALLBACK, ISSUER, App
from smtp_box import mailbox
from test_email_access import BROWSER, turn_on
from test_social_access import CALLBACK as BACK_FROM_GOOGLE
from test_social_access import CLIENT_ID, ORIGIN, SECRET, Google, come_back, google, query

from accounts.models import User
from accounts.sessions import AUTHENTICATED_AT
from applications.models import Client as OAuthClient
from audit.models import AuditEvent
from audit.services import SYSTEM, record
from authorization import organizations as registry
from authorization.catalog import SYSTEM_ROLES
from authorization.people import assign_role
from capabilities.catalog import CATALOG, GOOGLE, INVITATIONS
from organizations.models import Membership, Organization

__all__ = ["google"]
pytestmark = pytest.mark.django_db
NOBODY = "00000000-0000-0000-0000-000000000000"


@pytest.fixture
def ana(owner: User) -> Front:
    """Propietaria de la instancia."""
    return Front(owner)


@pytest.fixture
def home(owner: User) -> Organization:
    return Organization.objects.get(is_default=True)


@pytest.fixture
def member(person: User, home: Organization) -> User:
    Membership.objects.create(user=person, organization=home, status=Membership.Status.ACTIVE)
    return person


@pytest.fixture
def issuer(owner: User, settings: Settings) -> Any:
    settings.KRONIAM = replace(settings.KRONIAM, public_url=ISSUER)
    settings.ALLOWED_HOSTS = ["*"]
    oauth2_settings.reload()
    yield
    oauth2_settings.reload()


def last(action: str) -> AuditEvent:
    return AuditEvent.objects.filter(action=action).order_by("-id")[0]


def idle(front: Front, minutes: int) -> None:
    session = front.http.session
    session[AUTHENTICATED_AT] -= minutes * 60
    session.pop("console_seen_at", None)
    session.save()


# El recorrido entero


def test_from_an_empty_instance_to_a_person_with_permissions(
    ana: Front, home: Organization
) -> None:
    """Todo desde el front: la persona, el grupo, los permisos y lo que ve la aplicación."""
    base = f"organizations/{home.pk}/"
    made = ana.post(f"{base}members/", {"email": "Luis@x.org", "display_name": "Luis"}, status=201)
    luis = made["member"]["sub"]
    assert (made["member"]["status"], made["member"]["roles"]) == ("active", [])
    assert ana.get(f"people/{luis}/")["status"] == "invited"
    guest = Front()
    guest.post("auth/password/", {"token": made["link"]["token"], "password": PASSWORD})

    shop = ana.post(f"{base}applications/", {"code": "tienda", "name": "Tienda"}, status=201)
    app = f"{base}applications/{shop['id']}/"
    for code in ("facturas:leer", "facturas:crear"):
        ana.post(f"{app}permissions/", {"code": code, "name": code.title()}, status=201)
    role = {"code": "contable", "name": "Contable", "permissions": ["facturas:leer"]}
    assert ana.post(f"{app}roles/", role, status=201)["permissions"] == ["facturas:leer"]
    team = ana.post(f"{base}groups/", {"name": "Contabilidad"}, status=201)
    ana.put(f"{base}groups/{team['id']}/members/{luis}/")
    ana.put(f"{app}groups/{team['id']}/roles/contable/")

    guest.post("auth/login/", {"email": "luis@x.org", "password": PASSWORD})
    mine = guest.get("me/access/?application=tienda")
    assert (mine["roles"], mine["permissions"]) == (["contable"], ["facturas:leer"])
    # Cambiar el rol cambia en el acto lo que puede.
    both = {"permissions": ["facturas:crear", "facturas:leer"]}
    ana.put(f"{app}roles/contable/permissions/", both, status=200)
    assert guest.get("me/access/?application=tienda")["permissions"] == both["permissions"]
    ana.delete(f"{base}groups/{team['id']}/members/{luis}/")
    assert guest.get("me/access/?application=tienda")["permissions"] == []
    # Y todo queda anotado a nombre de quien lo hizo.
    changed = last("application_role.permissions_changed")
    assert str(changed.actor_id) == ana.get("me/")["id"]
    assert changed.metadata["added"] == "facturas:crear"


# Personas


def test_people(ana: Front) -> None:
    body = {"email": "luis@x.org", "display_name": "Luis"}
    made = ana.post("people/", body, status=201)
    path = f"people/{made['person']['id']}/"
    assert made["person"]["status"] == "invited"
    assert set(ana.post("people/", body, status=400)["fields"]) == {"email"}
    assert [p["email"] for p in ana.get("people/?q=LUI")["results"]] == ["luis@x.org"]

    renewed = ana.post(f"{path}link/")
    old = {"token": made["link"]["token"], "password": PASSWORD}
    assert Front().refused("post", "auth/password/", old, status=400) == "invalid_link"
    Front().post("auth/password/", {**old, "token": renewed["token"]})

    luis = Front()
    luis.post("auth/login/", {"email": "luis@x.org", "password": PASSWORD})
    ana.delete(f"{path}sessions/")
    luis.refused("get", "me/", status=401)
    assert ana.post(f"{path}suspend/")["status"] == "suspended"
    assert ana.refused("post", f"{path}suspend/", status=409) == "wrong_status"
    assert ana.post(f"{path}reactivate/")["status"] == "active"
    ana.delete(path)
    assert ana.refused("get", path, status=404) == "not_found"


def test_platform_roles_are_set_and_not_toggled(ana: Front, person: User) -> None:
    path = f"people/{person.pk}/roles/platform.auditor/"
    for _ in range(2):
        ana.put(path)
    assert [r["code"] for r in ana.get(f"people/{person.pk}/")["roles"]] == ["platform.auditor"]
    assert AuditEvent.objects.filter(action="role.granted", subject_id=person.pk).count() == 1
    for _ in range(2):
        ana.delete(path)
    assert ana.get(f"people/{person.pk}/")["roles"] == []
    # Los de una organización no se dan aquí, ni uno inventado.
    for code in ("org.owner", "inventado", "x" * 300):
        assert ana.refused("put", f"people/{person.pk}/roles/{code}/", status=404) == "not_found"


def test_nobody_is_left_without_an_owner(ana: Front, owner: User) -> None:
    path = f"people/{owner.pk}/"
    assert ana.refused("delete", f"{path}roles/platform.owner/", status=409) == "last_owner"
    for method, action in (("post", "suspend/"), ("delete", "sessions/"), ("delete", "")):
        assert ana.refused(method, path + action, status=409) == "own_account"


def test_the_catalogue_of_system_roles(ana: Front, person: User) -> None:
    rows = Front(person).get("system-roles/")["results"]
    assert {row["code"]: set(row["permissions"]) for row in rows} == {
        code: set(role.permissions) for code, role in SYSTEM_ROLES.items()
    }


# Quién puede


def test_an_administrator_only_reaches_their_organization(
    ana: Front, owner: User, person: User, home: Organization
) -> None:
    acme = ana.post("organizations/", {"name": "Acme", "slug": "acme"}, status=201)
    base = f"organizations/{acme['id']}/"
    registry.add_member(owner, Organization.objects.get(slug="acme"), person.email)
    eva = Front(person)
    assert eva.get("organizations/")["results"] == []
    assert eva.refused("get", base, status=404) == "not_found"

    ana.put(f"{base}members/{person.pk}/roles/org.admin/")

    assert [o["slug"] for o in eva.get("organizations/")["results"]] == ["acme"]
    assert set(eva.get(base)["permissions"]) == set(SYSTEM_ROLES["org.admin"].permissions)
    eva.post(f"{base}groups/", {"name": "Equipo"}, status=201)
    # Administra, pero no reparte poder ni cambia lo que se exige.
    for method, path, body in (
        ("put", f"members/{person.pk}/roles/org.owner/", None),
        ("put", "policies/", {"requires_second_factor": True, "max_login_age": None}),
        ("post", "suspend/", None),
    ):
        assert eva.refused(method, base + path, body, status=403) == "permission_denied"
    assert eva.refused("get", "people/", status=403) == "permission_denied"
    assert eva.refused("get", f"organizations/{home.pk}/", status=404) == "not_found"
    assert eva.refused("get", f"organizations/{NOBODY}/", status=404) == "not_found"


def test_what_the_organization_asks_reaches_the_api(ana: Front, home: Organization) -> None:
    base = f"organizations/{home.pk}/"
    body = {"requires_second_factor": False, "max_login_age": 8}
    assert ana.put(f"{base}policies/", body, status=200)["max_login_age"] == 8
    assert set(ana.put(f"{base}policies/", {**body, "max_login_age": 9}, status=400)["fields"])
    ana.put(f"{base}policies/", {"requires_second_factor": True, "max_login_age": None}, status=200)
    # También a quien la puso.
    assert ana.refused("get", base, status=403) == "second_factor_required"


def test_sensitive_changes_ask_for_the_password_again(
    ana: Front, member: User, home: Organization
) -> None:
    base = f"organizations/{home.pk}/members/{member.pk}/"
    idle(ana, 11)
    # Leer y lo corriente, no.
    ana.get(base)
    ana.post(f"{base}suspend/")
    ana.post(f"{base}reactivate/")
    assert ana.refused("put", f"{base}roles/org.admin/", status=403) == "confirmation_required"
    # Tras media hora sin usarla, tampoco se lee.
    idle(ana, 20)
    assert ana.refused("get", base, status=403) == "confirmation_required"
    ana.post("auth/confirm/", {"password": PASSWORD})
    ana.put(f"{base}roles/org.admin/")


# Organizaciones y miembros


def test_organizations(ana: Front, home: Organization) -> None:
    acme = ana.post("organizations/", {"name": "Acme", "slug": "acme"}, status=201)
    path = f"organizations/{acme['id']}/"
    same = {"name": "Otra", "slug": "acme"}
    assert set(ana.post("organizations/", same, status=400)["fields"]) == {"slug"}
    assert ana.post(f"{path}suspend/")["status"] == "suspended"
    assert ana.post(f"{path}reactivate/")["status"] == "active"
    default = f"organizations/{home.pk}/suspend/"
    assert ana.refused("post", default, status=409) == "default_organization"
    assert ana.refused("post", f"organizations/{NOBODY}/suspend/", status=404) == "not_found"


def test_members(ana: Front, person: User, home: Organization) -> None:
    base = f"organizations/{home.pk}/members/"
    # Quien ya tiene cuenta no recibe otro enlace.
    added = ana.post(base, {"email": person.email}, status=201)
    assert (added["link"], added["member"]["status"]) == (None, "active")
    again = {"email": person.email}
    assert ana.refused("post", base, again, status=409) == "already_member"
    assert [row["email"] for row in ana.get(f"{base}?q=eva")["results"]] == ["eva@x.org"]
    path = f"{base}{person.pk}/"
    ana.put(f"{path}roles/org.admin/")
    team = ana.post(f"organizations/{home.pk}/groups/", {"name": "Equipo"}, status=201)
    ana.put(f"organizations/{home.pk}/groups/{team['id']}/members/{person.pk}/")
    seen = ana.get(path)
    assert (seen["roles"], [g["name"] for g in seen["groups"]]) == (["org.admin"], ["Equipo"])

    assert ana.post(f"{path}suspend/")["status"] == "suspended"
    assert ana.refused("post", f"{path}suspend/", status=409) == "wrong_status"
    assert ana.post(f"{path}reactivate/")["status"] == "active"
    ana.delete(path)
    assert ana.refused("get", path, status=404) == "not_found"
    # Su cuenta sigue.
    assert ana.get(f"people/{person.pk}/")["status"] == "active"


def test_the_last_owner_of_an_organization_stays(
    ana: Front, owner: User, member: User, home: Organization
) -> None:
    path = f"organizations/{home.pk}/members/{member.pk}/"
    ana.put(f"{path}roles/org.owner/")
    for method, action in (("delete", "roles/org.owner/"), ("post", "suspend/"), ("delete", "")):
        found = ana.refused(method, path + action, status=409)
        assert found == "last_organization_owner"


def test_invitations(ana: Front, home: Organization, issuer: None) -> None:
    base = f"organizations/{home.pk}/invitations/"
    assert ana.refused("get", base, status=404) == "not_found"
    turn_on(INVITATIONS)
    ana = Front(User.objects.get(email="ana@x.org"))
    sent = ana.post(base, {"email": "luis@x.org"}, status=201)
    assert sent["link"]["url"] == f"{ISSUER}/invitation/{sent['link']['token']}/"
    (row,) = ana.get(base)["results"]
    assert (row["email"], row["by_email"]) == ("luis@x.org", False)
    ana.delete(f"{base}{row['id']}/")
    assert ana.refused("delete", f"{base}{row['id']}/", status=404) == "not_found"
    token = {"token": sent["link"]["token"]}
    assert Front().refused("post", "auth/invitation/", token, status=400) == "invalid_link"


# Grupos


def test_groups(ana: Front, owner: User, member: User, home: Organization) -> None:
    base = f"organizations/{home.pk}/groups/"
    team = ana.post(base, {"name": "Equipo"}, status=201)
    assert set(ana.post(base, {"name": "Equipo"}, status=400)["fields"])
    path = f"{base}{team['id']}/"
    for _ in range(2):
        ana.put(f"{path}members/{member.pk}/")
        ana.put(f"{path}roles/org.admin/")
    assert [m["email"] for m in ana.get(f"{path}members/")["results"]] == ["eva@x.org"]
    assert ana.get(path)["roles"] == ["org.admin"]
    # Lo que da el grupo vale al momento.
    eva = Front(member)
    assert "kroniam:members:manage" in eva.get(f"organizations/{home.pk}/")["permissions"]
    assert ana.refused("put", f"{path}roles/platform.owner/", status=404) == "not_found"
    outsider = User.objects.create_user("zoe@x.org", PASSWORD, status=User.Status.ACTIVE)
    assert ana.refused("put", f"{path}members/{outsider.pk}/", status=404) == "not_found"

    for _ in range(2):
        ana.delete(f"{path}members/{member.pk}/")
        ana.delete(f"{path}roles/org.admin/")
    assert eva.refused("get", f"organizations/{home.pk}/", status=404) == "not_found"
    ana.delete(path)
    assert ana.get(base)["results"] == []


def test_who_can_not_give_a_role_does_not_get_it_in_another_way(
    ana: Front, owner: User, member: User, home: Organization
) -> None:
    base = f"organizations/{home.pk}/"
    team = f"{base}groups/{ana.post(f'{base}groups/', {'name': 'Dirección'}, status=201)['id']}/"
    ana.put(f"{team}roles/org.owner/")
    ana.put(f"{team}members/{owner.pk}/")
    ana.put(f"{base}members/{member.pk}/roles/org.admin/")
    eva = Front(member)
    for method, path in (
        ("put", f"{team}members/{member.pk}/"),
        ("delete", f"{team}members/{owner.pk}/"),
        ("delete", team),
        ("post", f"{base}members/{owner.pk}/suspend/"),
        ("delete", f"{base}members/{owner.pk}/"),
    ):
        assert eva.refused(method, path, status=403) == "cannot_delegate"
    assert ana.get(team)["roles"] == ["org.owner"]


# Aplicaciones, permisos y roles


@pytest.fixture
def shop(ana: Front, home: Organization) -> str:
    """La ruta de la aplicación de pruebas."""
    base = f"organizations/{home.pk}/applications/"
    body = {"code": "tienda", "name": "Tienda", "resource": "https://api.tienda.example.org/"}
    return f"{base}{ana.post(base, body, status=201)['id']}/"


def test_applications(ana: Front, home: Organization, shop: str) -> None:
    base = f"organizations/{home.pk}/applications/"
    (row,) = ana.get(base)["results"]
    assert (row["owned"], row["in_use"], row["reads_members"]) == (True, True, False)
    assert set(ana.post(base, {"code": "tienda", "name": "X"}, status=400)["fields"]) == {"code"}
    changed = ana.patch(shop, {"active": False, "requires_resource": True})
    assert (changed["status"], changed["requires_resource"]) == ("disabled", True)
    assert ana.patch(shop, {"active": True})["requires_resource"] is True
    for path, field in (("first-party/", "first_party"), ("directory/", "reads_members")):
        ana.put(shop + path)
        assert ana.get(shop)[field] is True
        ana.delete(shop + path)
        assert ana.get(shop)[field] is False


def test_only_the_platform_trusts_an_application(
    ana: Front, member: User, home: Organization, shop: str
) -> None:
    ana.put(f"organizations/{home.pk}/members/{member.pk}/roles/org.owner/")
    eva = Front(member)
    assert eva.refused("put", f"{shop}first-party/", status=403) == "permission_denied"
    eva.put(f"{shop}directory/")


def test_an_application_used_by_another_organization(
    ana: Front, owner: User, person: User, shop: str
) -> None:
    acme = ana.post("organizations/", {"name": "Acme", "slug": "acme"}, status=201)
    ana.post(f"organizations/{acme['id']}/members/", {"email": person.email}, status=201)
    ana.put(f"organizations/{acme['id']}/members/{person.pk}/roles/org.owner/")
    ana.post(f"{shop}roles/", {"code": "lector", "name": "Lector"}, status=201)
    there = f"organizations/{acme['id']}/applications/{shop.split('/')[3]}/"
    eva = Front(person)
    assert eva.refused("get", there, status=404) == "not_found"

    ana.put(f"{shop}organizations/{acme['id']}/")

    names = [row["slug"] for row in ana.get(f"{shop}organizations/")["results"]]
    assert names == ["principal", "acme"]
    seen = eva.get(there)
    assert (seen["owned"], seen["in_use"]) == (False, True)
    # Concede sus roles a su gente; no la cambia ni ve con qué se identifica.
    assert [r["code"] for r in eva.get(f"{there}roles/")["results"]] == ["lector"]
    eva.put(f"{there}people/{person.pk}/roles/lector/")
    assert eva.get("me/access/?application=tienda")["roles"] == ["lector"]
    assert eva.refused("patch", there, {"active": False}, status=404) == "not_found"
    assert eva.refused("get", f"{there}clients/", status=404) == "not_found"
    role = {"code": "otro", "name": "Otro"}
    assert eva.refused("post", f"{there}roles/", role, status=404) == "not_found"

    ana.delete(f"{shop}organizations/{acme['id']}/")
    assert eva.refused("get", "me/access/?application=tienda", status=404) == "not_found"


def test_permissions_and_roles(ana: Front, member: User, home: Organization, shop: str) -> None:
    read = {"code": "facturas:leer", "name": "Ver las facturas"}
    ana.post(f"{shop}permissions/", read, status=201)
    for wrong in ("facturas", "Facturas:Leer", "facturas:", "a b:c", "x" * 101):
        found = ana.post(f"{shop}permissions/", {"code": wrong, "name": "X"}, status=400)
        assert set(found["fields"]) == {"code"}
    ana.post(f"{shop}permissions/", read, status=400)
    # Un rol con un permiso que no existe no se queda a medias.
    body: dict[str, Any] = {"code": "lector", "name": "Lector", "permissions": ["facturas:borrar"]}
    found = ana.post(f"{shop}roles/", body, status=400)
    assert found["fields"] == {"permissions": ["La aplicación no define facturas:borrar."]}
    # Dentro de una lista, dice cuál.
    several = {**body, "permissions": ["facturas:leer", "x" * 101]}
    (found,) = ana.post(f"{shop}roles/", several, status=400)["fields"]["permissions"]
    assert found.startswith("Elemento 2: ")
    assert ana.get(f"{shop}roles/")["results"] == []
    ana.post(f"{shop}roles/", {**body, "permissions": ["facturas:leer"]}, status=201)
    ana.put(f"{shop}people/{member.pk}/roles/lector/", {})
    eva = Front(member)
    assert eva.get("me/access/?application=tienda")["permissions"] == ["facturas:leer"]

    ana.delete(f"{shop}permissions/facturas:leer/")
    assert ana.get(f"{shop}permissions/")["results"] == []
    assert eva.get("me/access/?application=tienda")["permissions"] == []
    assert ana.refused("delete", f"{shop}permissions/facturas:leer/", status=404) == "not_found"
    ana.delete(f"{shop}roles/lector/")
    assert eva.get("me/access/?application=tienda")["roles"] == []
    assert last("application_role.deleted").metadata["role"] == "lector"


def test_granting_a_role_until_a_date(
    ana: Front, member: User, home: Organization, shop: str
) -> None:
    ana.post(f"{shop}roles/", {"code": "lector", "name": "Lector"}, status=201)
    path = f"{shop}people/{member.pk}/roles/lector/"
    june = (timezone.now() + timedelta(days=30)).isoformat()
    past = (timezone.now() - timedelta(days=1)).isoformat()
    for _ in range(2):
        ana.put(path, {"expires_at": june})
    (row,) = ana.get(f"{shop}people/")["results"]
    assert (row["email"], row["role"], row["in_force"]) == ("eva@x.org", "lector", True)
    assert row["expires_at"] is not None
    # Una fecha pasada no quita la que había.
    assert set(ana.put(path, {"expires_at": past}, status=400)["fields"]) == {"expires_at"}
    assert ana.get(f"{shop}people/")["results"] == [row]
    ana.put(path, {})
    assert ana.get(f"{shop}people/")["results"][0]["expires_at"] is None
    for _ in range(2):
        ana.delete(path)
    assert ana.get(f"{shop}people/")["results"] == []


def test_roles_of_groups(ana: Front, home: Organization, shop: str) -> None:
    ana.post(f"{shop}roles/", {"code": "lector", "name": "Lector"}, status=201)
    team = ana.post(f"organizations/{home.pk}/groups/", {"name": "Equipo"}, status=201)
    path = f"{shop}groups/{team['id']}/roles/lector/"
    for _ in range(2):
        ana.put(path)
    (row,) = ana.get(f"{shop}groups/")["results"]
    assert (row["name"], row["role"]) == ("Equipo", "lector")
    (given,) = ana.get(f"organizations/{home.pk}/groups/{team['id']}/")["application_roles"]
    assert (given["application"], given["role"]) == ("tienda", "lector")
    for _ in range(2):
        ana.delete(path)
    assert ana.get(f"{shop}groups/")["results"] == []


# Clientes, servicios y agentes


def test_a_web_client_made_from_the_front_works(
    ana: Front, member: User, shop: str, issuer: None
) -> None:
    ana = Front(User.objects.get(email="ana@x.org"))
    body = {"name": "Web", "kind": "web", "redirect_uris": [CALLBACK]}
    made = ana.post(f"{shop}clients/", body, status=201)
    path = f"{shop}clients/{made['client']['id']}/"
    client = OAuthClient.objects.get(client_id=made["client"]["client_id"])
    app = App(client, made["client_secret"], member)
    assert app.token(app.code()).status_code == 200

    # Los dos secretos valen mientras se cambia, y después solo el nuevo.
    renewed = ana.post(f"{path}secret/", {"keep_hours": 24})
    assert renewed["previous_until"] is not None
    assert app.token(app.code()).status_code == 200
    ana.delete(f"{path}previous-secret/")
    assert app.token(app.code()).status_code == 401
    app.secret = renewed["client_secret"]
    assert app.token(app.code()).status_code == 200
    # El secreto no se vuelve a ver.
    assert renewed["client_secret"] not in str(ana.get(f"{shop}clients/"))

    assert ana.post(f"{path}disable/")["enabled"] is False
    assert app.token("x").status_code == 401
    assert ana.post(f"{path}enable/")["enabled"] is True
    moved = ["https://nuevo.example.org/callback"]
    assert ana.patch(path, {"redirect_uris": moved})["redirect_uris"] == moved


@pytest.mark.parametrize(
    ("body", "field"),
    [
        ({"kind": "web"}, "redirect_uris"),
        ({"kind": "web", "redirect_uris": ["http://otro.example.org/"]}, "redirect_uris"),
        ({"kind": "web", "redirect_uris": ["javascript:alert(1)"]}, "redirect_uris"),
        ({"kind": "web", "redirect_uris": ["http://[::1"]}, "redirect_uris"),
        ({"kind": "otra"}, "kind"),
        ({"kind": "agent"}, "expires_at"),
        ({"kind": "agent", "responsible_id": NOBODY}, "responsible_id"),
    ],
)
def test_a_wrong_client_is_not_created(
    ana: Front, shop: str, body: dict[str, Any], field: str
) -> None:
    found = ana.post(f"{shop}clients/", {"name": "X", **body}, status=400)
    assert field in found["fields"], found
    assert ana.get(f"{shop}clients/")["results"] == []


def test_an_agent_with_its_own_permissions(
    ana: Front, member: User, shop: str, issuer: None
) -> None:
    """Un agente pide su token y la API de la aplicación sabe qué puede y quién responde."""
    ana = Front(User.objects.get(email="ana@x.org"))
    ana.post(f"{shop}permissions/", {"code": "facturas:leer", "name": "Ver"}, status=201)
    role = {"code": "lector", "name": "Lector", "permissions": ["facturas:leer"]}
    ana.post(f"{shop}roles/", role, status=201)
    body = {
        "name": "Asistente",
        "kind": "agent",
        "expires_at": (timezone.now() + timedelta(days=30)).isoformat(),
        "responsible_id": str(member.pk),
    }
    made = ana.post(f"{shop}clients/", body, status=201)
    path = f"{shop}clients/{made['client']['id']}/"
    assert made["client"]["responsible"]["email"] == "eva@x.org"
    ana.put(f"{path}roles/lector/")
    ana.put(f"{path}roles/lector/")
    assert ana.get(path)["roles"] == ["lector"]

    agent = OAuthClient.objects.get(pk=made["client"]["id"])
    asked = {
        "grant_type": "client_credentials",
        "client_id": agent.client_id,
        "client_secret": made["client_secret"],
        "resource": "https://api.tienda.example.org/",
    }
    token = Front().http.post("/oauth/token", asked).json()["access_token"]
    web = ana.post(f"{shop}clients/", {"name": "API", "kind": "api"}, status=201)
    checker = App(OAuthClient.objects.get(pk=web["client"]["id"]), web["client_secret"], member)
    seen = checker.introspect(token).json()
    assert (seen["subject_type"], seen["sub"]) == ("agent", agent.client_id)
    assert (seen["roles"], seen["permissions"]) == (["lector"], ["facturas:leer"])

    ana.delete(f"{path}roles/lector/")
    assert checker.introspect(token).json()["permissions"] == []
    ana.post(f"{path}disable/")
    assert checker.introspect(token).json() == {"active": False}


def test_only_machines_have_roles_and_only_servers_have_a_secret(ana: Front, shop: str) -> None:
    ana.post(f"{shop}roles/", {"code": "lector", "name": "Lector"}, status=201)
    body = {"name": "Front", "kind": "frontend", "redirect_uris": [CALLBACK]}
    made = ana.post(f"{shop}clients/", body, status=201)
    assert made["client_secret"] is None
    path = f"{shop}clients/{made['client']['id']}/"
    assert set(ana.put(f"{path}roles/lector/", status=400)["fields"]) == {"kind"}
    assert set(ana.post(f"{path}secret/", {}, status=400)["fields"]) == {"kind"}
    assert set(ana.post(f"{path}secret/", {"keep_hours": 25}, status=400)["fields"])


# La instancia y sus capacidades


def test_the_state_of_the_instance(ana: Front, owner: User, settings: Settings) -> None:
    found = ana.get("system/")
    assert found["version"] == version("kroniam")
    assert (found["public_url"], found["public_url_managed"]) == (None, False)
    assert (found["last_backup_at"], found["last_maintenance_at"]) == (None, None)
    assert "Dirección sin confirmar" in [one["title"] for one in found["notices"]]

    settings.KRONIAM = replace(settings.KRONIAM, public_url=ISSUER)
    record("maintenance.completed", actor=SYSTEM)
    found = ana.get("system/")
    assert (found["public_url"], found["public_url_managed"]) == (ISSUER, True)
    assert found["last_maintenance_at"]


def test_mail_from_nothing_to_working(ana: Front, owner: User, settings: Settings) -> None:
    before = {one["code"]: one for one in ana.get("capabilities/")["results"]}
    assert set(before) == set(CATALOG)
    assert (before["email"]["state"], before["email"]["test"]) == ("available", "message")
    assert ana.get("auth/")["methods"]["recovery"] is False
    secret = "-".join(["una", "clave", "de", "prueba"])

    path = "capabilities/email/"
    with mailbox() as box:
        box.password = secret
        values = {"host": "127.0.0.1", "port": str(box.port), "security": "none"}
        values |= {"sender": "iam@example.org"}
        saved = ana.put(path, {"values": values}, status=200)
        assert (saved["state"], saved["can_test"]) == ("incomplete", True)
        assert saved["reasons"] == ["Falta probarla."]
        # Sin probarlo no se activa, y lo que falla se dice.
        assert ana.refused("post", f"{path}activate/", status=409) == "not_ready"
        box.refuse = "RCPT"
        failed = ana.post(f"{path}test/", {})
        assert (failed["result"], failed["url"]) == ("failed", None)
        assert failed["detail"] == "El servidor no acepta enviar a tu dirección."
        box.refuse = ""
        assert ana.post(f"{path}test/", {})["result"] == "passed"
        # A quien la pide, y a nadie más.
        assert [to for to, _ in box.messages] == [owner.email]
    active = ana.post(f"{path}activate/")
    assert (active["state"], active["enabled"], active["pending"]) == ("active", True, False)

    # Lo que depende de él se enciende sin más, y desde entonces el front lo ofrece.
    settings.KRONIAM = replace(settings.KRONIAM, public_url=ISSUER)
    settings.ALLOWED_HOSTS = ["*"]
    assert ana.post("capabilities/recovery/activate/")["state"] == "active"
    assert ana.get("auth/")["methods"]["recovery"] is True
    assert ana.refused("post", f"{path}deactivate/", status=409) == "not_ready"
    assert ana.post("capabilities/recovery/deactivate/")["state"] == "disabled"
    assert ana.post(f"{path}deactivate/")["state"] == "disabled"


def test_a_secret_goes_in_and_never_comes_out(ana: Front, owner: User) -> None:
    secret = "-".join(["otra", "clave", "de", "prueba"])
    path = "capabilities/email/"
    values = {
        **{"host": "smtp.example.org", "port": "587", "security": "starttls"},
        **{"username": "kroniam", "password": secret, "sender": "iam@example.org"},
    }
    ana.put(path, {"values": values}, status=200)
    kept = {name: value for name, value in values.items() if name != "password"}
    ana.put(path, {"values": kept | {"sender": "hola@example.org"}}, status=200)
    shown = {one["name"]: one for one in ana.get(path)["settings"]}
    assert (shown["password"]["is_set"], shown["password"]["value"]) == (True, None)
    assert shown["sender"]["value"] == "hola@example.org"
    assert secret not in json.dumps(ana.get(path)) + json.dumps(ana.get("capabilities/"))
    assert secret not in str(list(AuditEvent.objects.values()))
    # Era para otra conexión: no se envía a un servidor nuevo sin volver a escribirla.
    found = ana.put(path, {"values": kept | {"host": "otro.example.org"}}, status=400)
    assert set(found["fields"]) == {"password"}


def test_wrong_data_leaves_nothing_behind(ana: Front, settings: Settings) -> None:
    path = "capabilities/email/"
    found = ana.put(path, {"values": {"port": "0", "color": "azul"}}, status=400)
    assert set(found["fields"]) == {"color"}
    found = ana.put(path, {"values": {"port": "0"}}, status=400)
    assert set(found["fields"]) == {"host", "port", "security", "sender"}
    assert ana.get(path)["state"] == "available"
    assert ana.refused("post", "capabilities/signup/activate/", status=409) == "not_ready"
    assert ana.get("capabilities/signup/")["state"] == "available"
    assert ana.refused("post", f"{path}test/", {}, status=409) == "not_ready"
    assert ana.refused("post", f"{path}restore/", status=409) == "not_ready"
    assert ana.refused("get", "capabilities/no-existe/", status=404) == "not_found"

    # Lo que fija el despliegue no se cambia aquí.
    fixed = {"host": "smtp.example.org", "port": "587", "security": "starttls"}
    settings.KRONIAM = replace(settings.KRONIAM, smtp=fixed)
    found = ana.put(path, {"values": {"host": "otro.example.org"}}, status=400)
    assert found["fields"] == {"host": ["Lo fija el despliegue."]}
    shown = {one["name"]: one for one in ana.get(path)["settings"]}
    assert (shown["host"]["managed"], shown["host"]["value"]) == (True, "smtp.example.org")


def test_going_back_to_what_worked(ana: Front, owner: User) -> None:
    path = "capabilities/email/"
    values = {"host": "127.0.0.1", "security": "none", "sender": "iam@example.org"}
    with mailbox() as box:
        ana.put(path, {"values": values | {"port": str(box.port)}}, status=200)
        ana.post(f"{path}test/", {})
        assert ana.post(f"{path}activate/")["can_restore"] is False
        found = ana.put(path, {"values": values | {"port": "1"}}, status=200)
        assert (found["pending"], found["can_restore"]) == (True, True)
        assert ana.post(f"{path}test/", {})["result"] == "failed"
        found = ana.post(f"{path}restore/")
        shown = {one["name"]: one["value"] for one in found["settings"]}
        assert (shown["port"], found["state"]) == (str(box.port), "active")


def test_a_provider_is_tried_by_the_person(owner: User, google: Google, settings: Settings) -> None:
    settings.ALLOWED_HOSTS, settings.CSRF_TRUSTED_ORIGINS = ["*"], [ORIGIN]
    ana = Front(owner, **BROWSER, HTTP_ORIGIN=ORIGIN)
    path = f"capabilities/{GOOGLE}/"
    values = {"client_id": CLIENT_ID, "client_secret": SECRET}
    saved = ana.put(path, {"values": values}, status=200)
    # La dirección exacta que hay que registrar allí.
    assert [one["value"] for one in saved["given"]] == [BACK_FROM_GOOGLE]
    assert SECRET not in json.dumps(saved)
    google.status = 401
    for expected, back in (("rejected", "/ajustes?error=rejected"), ("", "/ajustes")):
        google.status = 401 if expected else 200
        begun = ana.post(f"{path}test/", {"return_to": "/ajustes"})
        assert begun["result"] == "browser"
        assert come_back(ana.http, google, query(begun["url"]))["Location"] == back
        assert ana.get(path)["can_activate"] is (not expected)
    assert ana.post(f"{path}activate/")["state"] == "active"
    # Ni cuentas ni vínculos: solo era una prueba.
    assert not SocialAccount.objects.exists()


def test_only_who_manages_the_instance_changes_it(owner: User, person: User) -> None:
    assign_role(owner, person, "platform.auditor", None)
    eva = Front(person)
    assert eva.get("system/")["version"]
    assert eva.get("capabilities/email/")["state"] == "available"
    for method, action, body in (
        *(("put", "", {"values": {}}), ("post", "test/", {}), ("post", "activate/", None)),
        *(("post", "deactivate/", None), ("post", "restore/", None)),
    ):
        path = f"capabilities/email/{action}"
        assert eva.refused(method, path, body, status=403) == "permission_denied"


# Auditoría


def test_the_audit_says_who_did_what_from_the_front(ana: Front, person: User) -> None:
    ana.post(f"people/{person.pk}/suspend/")
    (event,) = ana.get(f"audit-events/?action=user.suspended&subject_id={person.pk}")["results"]
    assert event["actor_id"] == ana.get("me/")["id"]
    assert ana.get(f"audit-events/{event['id']}/")["outcome"] == "success"


def test_an_auditor_reads_everything_and_changes_nothing(
    owner: User, person: User, home: Organization
) -> None:
    assign_role(owner, person, "platform.auditor", None)
    eva = Front(person)
    base = f"organizations/{home.pk}/"
    for path in ("people/", "audit-events/", "organizations/", base, f"{base}members/"):
        eva.get(path)
    for method, path, body in (
        ("post", "people/", {"email": "x@x.org"}),
        ("post", "organizations/", {"name": "X", "slug": "x"}),
        ("post", f"{base}members/", {"email": "x@x.org"}),
        ("post", f"{base}groups/", {"name": "X"}),
        ("post", f"{base}applications/", {"code": "x", "name": "X"}),
        ("put", f"people/{person.pk}/roles/platform.owner/", None),
    ):
        assert eva.refused(method, path, body, status=403) == "permission_denied"
