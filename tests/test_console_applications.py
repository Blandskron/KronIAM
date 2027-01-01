"""Registrar una aplicación desde la consola (T3-07)."""

import re
import time
from dataclasses import replace
from typing import Any

import pytest
from django.contrib.auth.hashers import check_password
from django.test import Client
from pytest_django import Settings

from accounts.models import User
from accounts.sessions import AUTHENTICATED_AT
from applications import permissions
from applications.models import Application, ApplicationRole, ApplicationRoleAssignment
from applications.models import Client as OAuthClient
from audit.models import AuditEvent
from authorization import organizations, people
from organizations.models import Membership, Organization

ISSUER = "https://id.example.org"
CALLBACK = "https://notas.example.org/callback"


@pytest.fixture(autouse=True)
def issuer(settings: Settings) -> None:
    settings.KRONIAM = replace(settings.KRONIAM, public_url=ISSUER)


def text(response: Any) -> str:
    return str(response.content.decode())


def fresh(client: Client) -> Client:
    """Como si acabara de escribir la contraseña."""
    session = client.session
    session[AUTHENTICATED_AT] = int(time.time())
    session.save()
    return client


@pytest.fixture
def notes(owner_client: Client) -> Application:
    form = {"name": "Notas", "code": "notas", "resource": ""}
    response = owner_client.post("/console/applications/new/", form)
    assert response.status_code == 302
    return Application.objects.across_organizations().get(code="notas")


def base(application: Application) -> str:
    return f"/console/applications/{application.pk}/"


def test_the_list_starts_empty_and_registers(owner_client: Client) -> None:
    page = text(owner_client.get("/console/applications/"))
    assert "Todavía no hay ninguna" in page
    assert 'href="/console/applications/"' in text(owner_client.get("/console/"))
    form = {"name": "Notas", "code": "Notas!", "resource": "http://api"}
    page = text(owner_client.post("/console/applications/new/", form))
    assert "minúsculas" in page
    assert not Application.objects.across_organizations().exists()


def test_the_detail_shows_issuer_and_discovery_to_copy(
    owner_client: Client, notes: Application
) -> None:
    page = text(owner_client.get(base(notes)))
    assert f'id="issuer">{ISSUER}</code>' in page
    assert f"{ISSUER}/.well-known/openid-configuration" in page
    assert 'data-copy="issuer"' in page
    assert "/static/kroniam/copy" in page
    assert "<script>" not in page


def test_a_web_client_shows_its_secret_once(owner_client: Client, notes: Application) -> None:
    form = {"name": "Web", "kind": "web", "redirects": CALLBACK, "logouts": ""}
    page = text(fresh(owner_client).post(base(notes) + "clients/new/", form))
    secret = re.search(r'id="client-secret">([^<]+)<', page)
    assert secret
    client = OAuthClient.objects.get(application=notes)
    assert check_password(secret[1], client.client_secret)
    assert client.client_id in page
    detail = text(owner_client.get(base(notes) + f"clients/{client.pk}/"))
    assert secret[1] not in detail
    assert f'id="redirect-1">{CALLBACK}</code>' in detail

    # Otro secreto invalida el anterior, y por eso se confirma.
    renew = base(notes) + f"clients/{client.pk}/secret/"
    assert "deja de valer en el acto" in text(owner_client.post(renew))
    client.refresh_from_db()
    assert check_password(secret[1], client.client_secret)
    page = text(owner_client.post(renew, {"confirmed": "1"}))
    renewed = re.search(r'id="client-secret">([^<]+)<', page)
    assert renewed
    assert renewed[1] != secret[1]
    client.refresh_from_db()
    assert check_password(renewed[1], client.client_secret)
    assert not client.previous_secret

    # Sin corte, el anterior sigue un día y se puede anular antes, con confirmación.
    end = renew + "previous/"
    assert end not in text(owner_client.get(base(notes) + f"clients/{client.pk}/"))
    page = text(owner_client.post(renew, {"confirmed": "keep"}))
    assert "El anterior vale hasta" in page
    client.refresh_from_db()
    assert check_password(renewed[1], client.previous_secret)
    assert end in text(owner_client.get(base(notes) + f"clients/{client.pk}/"))
    assert "deja de funcionar en el acto" in text(owner_client.post(end))
    client.refresh_from_db()
    assert client.previous_secret
    owner_client.post(end, {"confirmed": "1"})
    client.refresh_from_db()
    assert not client.previous_secret


def test_a_secret_needs_a_recent_password(owner_client: Client, notes: Application) -> None:
    session = owner_client.session
    session[AUTHENTICATED_AT] = int(time.time()) - 3600
    session.save()
    form = {"name": "Web", "kind": "web", "redirects": CALLBACK, "logouts": ""}
    page = text(owner_client.post(base(notes) + "clients/new/", form))
    assert "contraseña" in page
    assert not OAuthClient.objects.exists()


@pytest.mark.parametrize(
    ("kind", "redirects", "secret", "error"),
    [
        ("frontend", CALLBACK, False, None),
        ("api", "", True, None),
        ("api", CALLBACK, False, "no lleva retornos"),
        ("web", "", False, "redirect"),
        ("web", "http://notas.example.org/", False, "https"),
    ],
)
def test_each_kind_of_client(
    owner_client: Client,
    notes: Application,
    kind: str,
    redirects: str,
    secret: bool,
    error: str | None,
) -> None:
    form = {"name": kind, "kind": kind, "redirects": redirects, "logouts": ""}
    page = text(fresh(owner_client).post(base(notes) + "clients/new/", form))
    if error:
        assert not OAuthClient.objects.exists()
        assert "k-alert" in page or "error" in page
        return
    client = OAuthClient.objects.get()
    assert client.kind == kind
    assert ('id="client-secret"' in page) is secret


def test_redirects_change_and_client_turns_off(owner_client: Client, notes: Application) -> None:
    form = {"name": "Web", "kind": "web", "redirects": CALLBACK, "logouts": ""}
    fresh(owner_client).post(base(notes) + "clients/new/", form)
    client = OAuthClient.objects.get()
    page = base(notes) + f"clients/{client.pk}/"
    new = "https://notas.example.org/otra\nhttps://notas.example.org/mas"
    owner_client.post(page + "redirects/", {"redirects": new, "logouts": ""})
    client.refresh_from_db()
    assert client.redirect_uris == "https://notas.example.org/otra https://notas.example.org/mas"
    owner_client.post(page + "enabled/", {"enabled": "0"})
    client.refresh_from_db()
    assert not client.enabled
    assert AuditEvent.objects.filter(action="client.disabled").exists()


def test_roles_are_defined_granted_and_revoked(
    owner_client: Client, notes: Application, owner: User
) -> None:
    owner_client.post(base(notes) + "roles/", {"name": "Editor", "code": "editor"})
    assert "editor" in text(owner_client.get(base(notes)))
    luis, _, _ = people.create(owner, "luis@x.org", "Luis")
    luis.status = User.Status.ACTIVE
    luis.save()
    grant = {"email": "luis@x.org", "role": "editor", "until": "2099-01-31"}
    page = text(fresh(owner_client).post(base(notes) + "grants/", grant, follow=True))
    assert "Rol concedido" in page
    assignment = ApplicationRoleAssignment.objects.across_organizations().get()
    assert assignment.expires_at
    assert assignment.expires_at.isoformat().startswith("2099-02-01")
    # A quien no es de la organización, no.
    grant["email"] = "nadie@x.org"
    page = text(owner_client.post(base(notes) + "grants/", grant, follow=True))
    assert "Rol concedido" not in page
    owner_client.post(base(notes) + f"grants/{assignment.pk}/revoke/")
    assert not ApplicationRoleAssignment.objects.across_organizations().exists()
    assert AuditEvent.objects.filter(action="application_role.revoked").exists()


def test_permissions_are_defined_and_given_inside_roles(
    owner_client: Client, notes: Application
) -> None:
    fresh(owner_client)
    wrong = {"name": "Leer", "code": "leer"}
    answer = owner_client.post(base(notes) + "permissions/", wrong, follow=True)
    assert "recurso:acción" in text(answer)
    for code in ("notas:leer", "notas:escribir"):
        owner_client.post(base(notes) + "permissions/", {"name": code, "code": code})
    owner_client.post(base(notes) + "roles/", {"name": "Editor", "code": "editor"})
    role = ApplicationRole.objects.get()
    own = base(notes) + f"roles/{role.pk}/"
    assert f'href="{own}"' in text(owner_client.get(base(notes)))

    # Cada cambio toca solo el suyo.
    for code in ("notas:leer", "notas:escribir"):
        owner_client.post(own + "permissions/", {"permission": code, "give": "1"})
    assert permissions.given_by(notes, ["editor"]) == ["notas:escribir", "notas:leer"]
    owner_client.post(own + "permissions/", {"permission": "notas:escribir"})
    assert permissions.given_by(notes, ["editor"]) == ["notas:leer"]
    page = text(owner_client.get(own))
    assert 'aria-label="Quitar notas:leer"' in page
    assert 'aria-label="Añadir notas:escribir"' in page
    unknown = {"permission": "notas:borrar", "give": "1"}
    assert "no define notas:borrar" in text(
        owner_client.post(own + "permissions/", unknown, follow=True)
    )

    # Eliminar se confirma antes, y lo que daba desaparece.
    leer = notes.defined_permissions.get(code="notas:leer")
    remove = base(notes) + f"permissions/{leer.pk}/delete/"
    assert "deja de recibirlo" in text(owner_client.post(remove))
    assert permissions.given_by(notes, ["editor"]) == ["notas:leer"]
    owner_client.post(remove, {"confirmed": "1"})
    assert permissions.given_by(notes, ["editor"]) == []
    assert "No se puede deshacer" in text(owner_client.post(own + "delete/"))
    assert "Rol eliminado" in text(
        owner_client.post(own + "delete/", {"confirmed": "1"}, follow=True)
    )
    assert owner_client.get(own).status_code == 404


def test_what_a_role_gives_needs_a_recent_password(
    owner_client: Client, notes: Application, owner: User
) -> None:
    permissions.define(owner, notes, "notas:leer", "Leer")
    owner_client.post(base(notes) + "roles/", {"name": "Editor", "code": "editor"})
    own = base(notes) + f"roles/{ApplicationRole.objects.get().pk}/"
    session = owner_client.session
    session[AUTHENTICATED_AT] = int(time.time()) - 3600
    session.save()
    asked = owner_client.post(own + "permissions/", {"permission": "notas:leer", "give": "1"})
    assert "contraseña" in text(asked)
    assert permissions.given_by(notes, ["editor"]) == []


def test_an_application_is_shared_with_another_organization(
    owner_client: Client, notes: Application, owner: User
) -> None:
    # Con una sola organización no hay nada que compartir.
    assert "Otras organizaciones" not in text(owner_client.get(base(notes)))
    acme = organizations.create(owner, "Acme", "acme")
    fresh(owner_client)
    assert f'<option value="{acme.pk}">Acme</option>' in text(owner_client.get(base(notes)))
    share = base(notes) + "organizations/"
    assert "Elige una organización" in text(owner_client.post(share, follow=True))
    page = text(owner_client.post(share, {"organization": str(acme.pk)}, follow=True))
    assert "Acme ya puede usarla" in page
    assert 'aria-label="Retirar la aplicación a Acme"' in page
    using = Organization.objects.filter(application_accesses__application=notes)
    assert using.filter(pk=acme.pk).exists()

    withdraw = share + f"{acme.pk}/withdraw/"
    assert "dejan de poder entrar" in text(owner_client.post(withdraw))
    assert using.filter(pk=acme.pk).exists()
    owner_client.post(withdraw, {"confirmed": "1"})
    assert not using.filter(pk=acme.pk).exists()
    unknown = {"organization": "5e2b6b39-0a53-4b52-a7a5-0d4b0b1f0a01"}
    assert owner_client.post(share, unknown).status_code == 404


def test_the_application_turns_off(owner_client: Client, notes: Application) -> None:
    owner_client.post(base(notes) + "active/", {"active": "0"})
    notes.refresh_from_db()
    assert notes.status == Application.Status.DISABLED


def test_without_permission_nothing_is_seen(client: Client, person: User) -> None:
    client.force_login(person)
    assert client.get("/console/applications/").status_code == 404


def test_another_organization_is_not_reachable(
    owner_client: Client, notes: Application, owner: User
) -> None:
    other = Organization.objects.create(name="Otra", slug="otra")
    Membership.objects.create(user=owner, organization=other, status="active")
    Application.objects.across_organizations().filter(pk=notes.pk).update(organization=other)
    assert owner_client.get(base(notes)).status_code == 404
