"""Sesiones, panel personal y confirmación de la contraseña."""

import re
from datetime import timedelta
from importlib import import_module
from typing import Any

import pytest
from conftest import PASSWORD
from django.apps import apps
from django.contrib.sessions.backends.base import UpdateError
from django.contrib.sessions.models import Session
from django.test import Client
from django.utils import timezone

from accounts.models import PasswordLink, User, UserSession
from accounts.services import issue_password_link
from accounts.sessions import close_sessions, device, open_sessions
from audit.models import AuditEvent
from audit.services import CLI
from authorization import people
from authorization.models import RoleAssignment
from authorization.services import system_role

NEW = "otra frase larga y distinta"
CHROME = (
    "Mozilla/5.0 (Windows NT 10.0; Win64; x64) AppleWebKit/537.36 (KHTML, like Gecko) "
    "Chrome/143.0.0.0 Safari/537.36"
)
MINUTE = 60


def enter(email: str = "eva@x.org", password: str = PASSWORD, **headers: str) -> Client:
    client = Client(**headers)  # type: ignore[arg-type]
    response = client.post("/login/", {"email": email, "password": password})
    assert response.status_code == 302
    return client


def is_open(client: Client) -> bool:
    return client.get("/account/").status_code == 200


def text(response: Any) -> str:
    return str(response.content.decode())


def outcomes(action: str) -> list[tuple[str, str]]:
    events = AuditEvent.objects.filter(action=action).order_by("pk")
    return [(e.actor_type, e.outcome) for e in events]


def wait(client: Client, minutes: float) -> None:
    """Hace pasar el tiempo para una sesión."""
    session = client.session
    for name in ("authenticated_at", "console_seen_at"):
        if name in session:
            session[name] -= int(minutes * MINUTE)
    session.save()


# Sesiones


def test_sessions_are_listed_and_closed_one_by_one(person: User) -> None:
    here = enter(HTTP_USER_AGENT=CHROME, REMOTE_ADDR="2001:db8::1")
    phone = enter(HTTP_USER_AGENT="Mozilla/5.0 (iPhone; ...) Safari/604.1")
    third = enter()

    page = text(here.get("/account/"))

    assert "Chrome en Windows · esta sesión" in page
    assert "Safari en iPhone" in page
    assert "Dispositivo desconocido" in page
    assert "2001:db8::1" in page
    for client in (here, phone, third):
        assert str(client.session.session_key) not in page
    # La propia no se ofrece cerrar.
    links = re.findall(r'action="(/account/sessions/[\w-]{36}/close/)"', page)
    assert page.count('aria-label="Cerrar ') == 2
    assert len(links) == 3

    target = UserSession.objects.get(session_id=phone.session.session_key)
    assert "Sesión cerrada" in text(here.post(f"/account/sessions/{target.pk}/close/", follow=True))

    # En su siguiente petición.
    assert not is_open(phone)
    assert is_open(third)
    here.post("/account/sessions/close/")
    assert not is_open(third)
    assert is_open(here)
    events = AuditEvent.objects.filter(action="session.revoked")
    assert [e.metadata for e in events.order_by("pk")] == [{"count": 1}, {"count": 1}]


def test_sessions_of_another_person_are_out_of_reach(owner: User, person: User) -> None:
    eva, ana = enter(), enter(owner.email)
    target = UserSession.objects.get(user=owner)

    assert str(target.pk) not in text(eva.get("/account/"))
    eva.post(f"/account/sessions/{target.pk}/close/")
    eva.post("/account/sessions/close/")

    assert is_open(ana)
    assert not AuditEvent.objects.filter(action="session.revoked").exists()


def test_registry_follows_the_session(person: User) -> None:
    client = enter()
    assert UserSession.objects.count() == Session.objects.count() == 1
    client.post("/logout/")
    assert not UserSession.objects.exists()

    # Una caducada no se muestra, aunque aún no se haya limpiado.
    enter()
    Session.objects.update(expire_date=timezone.now() - timedelta(seconds=1))
    assert not open_sessions(person).exists()


def test_last_activity(person: User) -> None:
    client = enter()
    Session.objects.update(expire_date=timezone.now() + timedelta(days=13))
    assert timezone.now() - open_sessions(person).get().last_seen_at >= timedelta(days=1)  # type: ignore[attr-defined]

    client.get("/account/")
    assert timezone.now() - open_sessions(person).get().last_seen_at < timedelta(minutes=1)  # type: ignore[attr-defined]


def test_request_in_progress_does_not_revive_a_closed_session(person: User) -> None:
    client = enter()
    session = client.session
    close_sessions(person)

    with pytest.raises(UpdateError):
        session.save()
    assert not Session.objects.exists()


def test_upgrade_closes_sessions_that_were_not_registered(person: User) -> None:
    client = enter()
    UserSession.objects.all().delete()
    assert is_open(client)

    migration = import_module("accounts.migrations.0003_user_session")
    migration.close_unregistered(apps, None)

    assert not is_open(client)


@pytest.mark.parametrize(
    ("agent", "expected"),
    [
        (CHROME, "Chrome en Windows"),
        (CHROME + " Edg/143.0", "Edge en Windows"),
        (
            "Mozilla/5.0 (X11; Linux x86_64; rv:140.0) Gecko/20100101 Firefox/140.0",
            "Firefox en Linux",
        ),
        (
            "Mozilla/5.0 (Macintosh; Intel Mac OS X 10_15) Version/19.0 Safari/605.1",
            "Safari en macOS",
        ),
        ("Mozilla/5.0 (Linux; Android 16) Chrome/143.0 Mobile Safari/537.36", "Chrome en Android"),
        ("Mozilla/5.0 (iPhone; CPU iPhone OS 19_0 like Mac OS X) CriOS/143", "Chrome en iPhone"),
        ("curl/8.0", "Dispositivo desconocido"),
        ("", "Dispositivo desconocido"),
    ],
)
def test_device_name(agent: str, expected: str) -> None:
    assert device(agent) == expected


def test_strange_headers_do_not_prevent_logging_in(person: User) -> None:
    client = enter(HTTP_USER_AGENT="<script>" + "x" * 5000, REMOTE_ADDR="raro")

    row = UserSession.objects.get()
    assert (row.address, len(row.user_agent)) == (None, 256)
    assert "<script>x" not in text(client.get("/account/"))


def test_owner_closes_the_sessions_of_a_person(owner_client: Client, person: User) -> None:
    owner = User.objects.get(email="ana@x.org")
    eva = enter()
    base = f"/console/people/{person.pk}/"
    assert "Cerrar sus sesiones" in text(owner_client.get(base))

    page = text(owner_client.post(f"{base}sessions/close/", follow=True))

    assert "Sesiones cerradas" in page
    assert "Cerrar sus sesiones" not in page
    assert not is_open(eva)
    # Puede volver a entrar: no es una suspensión.
    assert is_open(enter())
    with pytest.raises(people.OwnAccountError):
        people.revoke_sessions(owner, owner)
    event = AuditEvent.objects.get(action="session.revoked")
    assert (event.actor_id, event.subject_id) == (owner.pk, person.pk)


# Panel personal


def test_ordinary_person_has_an_account_and_no_console(person: User) -> None:
    client = enter()

    assert client.get("/")["Location"] == "/account/"
    page = text(client.get("/account/"))
    assert "eva@x.org" in page
    assert "/console/" not in page
    assert client.get("/console/").status_code == 404


def test_administrator_reaches_both(owner_client: Client) -> None:
    assert 'href="/console/"' in text(owner_client.get("/account/"))
    assert 'href="/account/"' in text(owner_client.get("/console/"))


def test_name_changes_and_nothing_else(person: User) -> None:
    client = enter()
    form = {"display_name": " Eva ", "email": "x@x.org", "status": "suspended", "is_superuser": "1"}

    assert "Nombre guardado" in text(client.post("/account/", form, follow=True))
    client.post("/account/", form)

    person.refresh_from_db()
    assert (person.display_name, person.email) == ("Eva", "eva@x.org")
    assert (person.status, person.is_superuser) == ("active", False)
    # Guardar lo mismo no es un cambio.
    assert outcomes("user.updated") == [("user", "success")]


def test_password_change_keeps_only_this_session(person: User) -> None:
    here, other = enter(), enter()
    before = here.session.session_key
    issue_password_link(person, timedelta(hours=1), CLI)
    form = {"current": PASSWORD, "password": NEW, "password_again": NEW}

    page = here.post("/account/password/", form, follow=True)

    assert "Contraseña cambiada" in text(page)
    assert is_open(here)
    assert here.session.session_key != before
    assert not is_open(other)
    assert not PasswordLink.objects.exists()
    assert is_open(enter(password=NEW))
    login = {"email": "eva@x.org", "password": PASSWORD}
    assert Client().post("/login/", login).status_code == 200
    event = AuditEvent.objects.get(action="password.changed")
    assert (event.actor_id, event.metadata) == (person.pk, {"via": "account"})


@pytest.mark.parametrize(
    ("change", "message"),
    [
        ({"current": "equivocada"}, "La contraseña no es correcta"),
        ({"current": ""}, "obligatorio"),
        ({"password_again": "otra"}, "no coinciden"),
        ({"password": "corta", "password_again": "corta"}, "demasiado corta"),
    ],
)
def test_rejected_password_change(person: User, change: dict[str, str], message: str) -> None:
    client, other = enter(), enter()
    form = {"current": PASSWORD, "password": NEW, "password_again": NEW} | change

    page = text(client.post("/account/password/", form))

    assert message in page
    assert NEW not in page
    assert is_open(client)
    assert is_open(other)


def test_stolen_session_cannot_guess_the_password(person: User) -> None:
    client = enter()
    form = {"current": "equivocada", "password": NEW, "password_again": NEW}
    for _ in range(10):
        assert client.post("/account/password/", form).status_code == 200

    response = client.post("/account/password/", form | {"current": PASSWORD})

    assert response.status_code == 429
    assert int(response["Retry-After"]) > 0
    assert outcomes("password.changed") == [("user", "failure")] * 10


# Confirmación de la contraseña


def test_console_asks_again_after_30_idle_minutes(owner: User) -> None:
    client = enter(owner.email)
    wait(client, 29)
    assert client.get("/console/system/").status_code == 200
    # Usarla renueva el plazo; usar la cuenta, no.
    wait(client, 29)
    assert "<h1 id" in text(client.get("/console/system/"))
    wait(client, 31)
    for path in ("/console/system/?a=1", "/django-admin/"):
        assert is_open(client)
        page = client.get(path)
        assert "Confirma que eres tú" in text(page)
        assert "Identificador" not in text(page)
    before = client.session.session_key

    wrong = client.post(
        "/console/system/?a=1", {"confirm_method": "GET", "confirm_password": "mal"}
    )
    assert "La contraseña no es correcta" in text(wrong)
    right = {"confirm_method": "GET", "confirm_password": PASSWORD}
    response = client.post("/console/system/?a=1", right)

    assert response["Location"] == "/console/system/?a=1"
    assert client.get("/console/system/").status_code == 200
    assert client.get("/django-admin/").status_code == 200
    assert client.session.session_key != before
    assert UserSession.objects.count() == 1
    assert outcomes("session.confirmed") == [("user", "failure"), ("user", "success")]


def test_confirming_does_not_reveal_the_console(person: User) -> None:
    client = enter()
    wait(client, 60)

    assert client.get("/console/").status_code == 404
    right = {"confirm_method": "GET", "confirm_password": PASSWORD}
    assert client.post("/console/", right).status_code == 404


def test_sensitive_operation_continues_after_confirming(owner: User, person: User) -> None:
    client = enter(owner.email)
    url = f"/console/people/{person.pk}/roles/"
    wait(client, 11)

    page = text(client.post(url, {"role": "platform.auditor"}))

    assert "Confirma que eres tú" in page
    assert 'name="role" value="platform.auditor"' in page
    roles = RoleAssignment.objects.across_organizations().filter(user=person)
    assert not roles.exists()
    # Declarar otro método no salta la comprobación.
    client.post(url, {"role": "platform.auditor", "confirm_method": "GET"})
    assert not roles.exists()

    form = {"role": "platform.auditor", "confirm_method": "POST", "confirm_password": PASSWORD}
    assert "Rol concedido" in text(client.post(url, form, follow=True))
    assert roles.exists()


@pytest.mark.parametrize("action", ["roles/", "roles/{role}/revoke/", "link/", "delete/"])
def test_every_sensitive_operation_asks(owner: User, person: User, action: str) -> None:
    role = RoleAssignment.objects.create(user=person, role=system_role("platform.auditor"))
    client = enter(owner.email)
    url = f"/console/people/{person.pk}/{action.format(role=role.pk)}"
    form = {"role": "platform.owner", "confirm": "on"}
    wait(client, 11)

    assert "Confirma que eres tú" in text(client.post(url, form))
    person.refresh_from_db()
    assert person.status == "active"
    assert not PasswordLink.objects.exists()
    assert RoleAssignment.objects.across_organizations().get(user=person) == role
    # Recién confirmada, no vuelve a preguntar.
    confirmed = {**form, "confirm_method": "POST", "confirm_password": PASSWORD}
    assert "Confirma que eres tú" not in text(client.post(url, confirmed, follow=True))


def test_confirmation_shares_the_login_limit(owner: User, person: User) -> None:
    client = enter(owner.email)
    wait(client, 31)
    for _ in range(10):
        client.post("/console/", {"confirm_method": "GET", "confirm_password": "mal"})

    right = {"confirm_method": "GET", "confirm_password": PASSWORD}
    assert client.post("/console/", right).status_code == 429
