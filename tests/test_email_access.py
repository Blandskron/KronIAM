"""Recuperación y verificación (T4-04), código (T4-12) y registro abierto (T4-13) por correo."""

import re
import threading
from collections.abc import Callable, Iterator
from dataclasses import replace
from datetime import timedelta
from typing import Any

import pytest
from allauth.mfa.models import Authenticator
from allauth.socialaccount.models import SocialAccount
from conftest import PASSWORD
from django.contrib.sessions.models import Session
from django.db import connection
from django.test import Client
from django.test.utils import CaptureQueriesContext
from django.utils import timezone
from processes import run_together
from pytest_django import Settings
from smtp_box import Mailbox, mailbox, read

from account_portal.personal_data import export
from accounts.models import (
    EXPIRING,
    EmailChangeLink,
    LoginCode,
    PasswordLink,
    RecoveryLink,
    SignupLink,
    User,
    VerificationLink,
)
from accounts.sessions import AUTHENTICATED_AT
from audit.models import AuditEvent
from audit.services import CLI
from authorization import people
from authorization.models import RoleAssignment
from capabilities import services as capabilities
from capabilities.catalog import CATALOG, LOGIN_CODE, RECOVERY, SIGNUP
from capabilities.email import EMAIL
from capabilities.services import CapabilityError, State
from core import background
from email_access import services
from installation import maintenance
from organizations.models import Membership, Organization

NEW = "otra frase larga y distinta"
FORM = {"password": NEW, "password_again": NEW}
ORIGIN = "https://id.example.org"
BROWSER: dict[str, Any] = {"HTTP_HOST": "id.example.org", "HTTP_X_FORWARDED_PROTO": "https"}


@pytest.fixture
def box(owner: User, settings: Settings) -> Iterator[Mailbox]:
    """Correo activo y todo lo que depende de él."""
    settings.KRONIAM = replace(settings.KRONIAM, public_url=ORIGIN)
    settings.ALLOWED_HOSTS = ["*"]
    with mailbox() as found:
        capabilities.add(EMAIL, CLI)
        values = {"host": "127.0.0.1", "port": str(found.port), "security": "none"}
        capabilities.configure(EMAIL, values | {"sender": "iam@example.org"}, CLI)
        assert capabilities.check(EMAIL, CLI, "ana@x.org") == ""
        capabilities.activate(EMAIL, CLI)
        for code in (RECOVERY, SIGNUP, LOGIN_CODE):
            turn_on(code)
        found.messages.clear()
        yield found


def turn_on(code: str) -> None:
    capabilities.add(CATALOG[code], CLI)
    capabilities.activate(CATALOG[code], CLI)


def link(box: Mailbox, start: str) -> str:
    """La ruta del enlace del último mensaje."""
    found = re.search(rf"{ORIGIN}({start}[\w-]{{43}}/)\r?\n", read(box.messages[-1][1])[1])
    assert found, box.messages[-1][1]
    return found[1]


def code_in(box: Mailbox) -> str:
    found = re.search(r"^(\d{4} \d{4})\r?$", read(box.messages[-1][1])[1], re.M)
    assert found
    return found[1]


def text(response: Any) -> str:
    return str(response.content.decode())


def visitor(**extra: str) -> Client:
    return Client(**(BROWSER | extra))


def log_in(client: Client, email: str, password: str) -> bool:
    client.post("/login/", {"email": email, "password": password})
    return "_auth_user_id" in client.session


def neutral(response: Any) -> tuple[Any, ...]:
    """Lo que se ve desde fuera, sin lo que cambia en cada petición."""
    body = re.sub(r'(csrfmiddlewaretoken" value=")\w+', r"\1", text(response))
    return response.status_code, body, sorted(response.cookies)


# Capacidades


@pytest.mark.parametrize("path", ["/recover/", "/signup/", "/signup/x/", "/login/code/"])
def test_deactivated_does_not_exist(client: Client, person: User, path: str) -> None:
    assert client.get(path).status_code == 404
    assert client.post(path, {"email": "eva@x.org", **FORM}).status_code == 404
    page = text(client.get("/login/"))
    assert "/recover/" not in page
    assert "/signup/" not in page
    assert "/login/code/" not in page
    client.force_login(person)
    assert client.post("/account/email/").status_code == 404
    assert client.get("/account/email/change/").status_code == 404
    assert "Cambiar correo" not in text(client.get("/account/"))
    assert "Verificar correo" not in text(client.get("/account/"))


def test_they_need_email_and_an_address(owner: User, settings: Settings) -> None:
    capability = CATALOG[RECOVERY]
    capabilities.add(capability, CLI)
    status = capabilities.status(capability)
    assert status.state is State.INCOMPLETE
    assert status.reasons[0] == "Necesita «Correo SMTP» activa."
    settings.KRONIAM = replace(settings.KRONIAM, public_url=None)
    assert "KRONIAM_PUBLIC_URL" in capabilities.status(capability).reasons[-1]
    with pytest.raises(CapabilityError):
        capabilities.activate(capability, CLI)


def test_they_are_activated_without_a_check(owner_client: Client, box: Mailbox) -> None:
    capabilities.deactivate(CATALOG[SIGNUP], CLI)
    session = owner_client.session
    session[AUTHENTICATED_AT] = int(timezone.now().timestamp())
    session.save()
    url = "/console/capabilities/signup/"

    page = text(owner_client.get(url, **BROWSER))
    assert "Desactivada" in page
    assert "Probar" not in page
    assert "Configurar" not in page
    assert "Última prueba" not in page
    owner_client.post(f"{url}activate/", **BROWSER)
    assert capabilities.in_use(SIGNUP)
    # El correo no se puede apagar mientras otra lo necesita.
    with pytest.raises(CapabilityError, match="Recuperación por correo"):
        capabilities.deactivate(EMAIL, CLI)


def test_login_page_offers_what_is_active(box: Mailbox) -> None:
    page = text(visitor().get("/login/?next=/account/"))
    assert 'href="/recover/"' in page
    assert 'href="/signup/"' in page
    assert 'href="/login/code/?next=%2Faccount%2F"' in page


# La respuesta no dice si hay cuenta


@pytest.mark.parametrize("path", ["/recover/", "/signup/", "/login/code/"])
def test_answers_do_not_tell_who_has_an_account(
    box: Mailbox, person: User, path: str, monkeypatch: pytest.MonkeyPatch
) -> None:
    User.objects.create_user("suspendida@x.org", PASSWORD, status=User.Status.SUSPENDED)
    waiting: list[Callable[[], object]] = []
    monkeypatch.setattr(background, "run", waiting.append)

    # La primera petición de esta dirección crea sus contadores.
    visitor().post(path, {"email": "otra@x.org"})
    waiting.clear()
    seen: list[tuple[Any, ...]] = []
    queries = []
    for email in ("eva@x.org", "nadie@x.org", "suspendida@x.org"):
        client = visitor()
        with CaptureQueriesContext(connection) as captured:
            response = client.post(path, {"email": email})
        seen.append(neutral(response))
        queries.append([re.sub(r"'[^']*'|\d+", "?", q["sql"]) for q in captured])
        if response.status_code == 302:
            # El código lleva a otra página, que tampoco lo dice.
            seen[-1] += neutral(client.get(response["Location"]))

    assert seen[0] == seen[1] == seen[2]
    # Tampoco por lo que tarda: antes de responder no se mira si existe.
    assert not any("accounts_user" in sql for found in queries for sql in found)
    assert len({len(found) for found in queries}) == 1
    assert len(waiting) == 3
    assert not box.messages


# Recuperación


def test_recovery_changes_the_password_once_and_closes_sessions(box: Mailbox, person: User) -> None:
    before = visitor()
    assert log_in(before, "eva@x.org", PASSWORD)
    client = visitor()

    assert "Mira tu correo" in text(client.post("/recover/", {"email": " EVA@x.org "}))
    assert [to for to, _ in box.messages] == ["eva@x.org"]
    url = link(box, "/recover/")
    token = url.split("/")[2]
    assert token not in str(list(RecoveryLink.objects.values()))
    assert token not in str(list(AuditEvent.objects.values()))

    assert client.post(url, FORM)["Location"] == "/login/"
    # No inicia sesión: cuando haya segundo factor, no lo salta.
    assert "_auth_user_id" not in client.session
    assert before.get("/account/").status_code == 302
    assert client.get(url).status_code == 404
    assert log_in(client, "eva@x.org", NEW)
    person.refresh_from_db()
    assert person.email_verified_at
    changed = AuditEvent.objects.get(action="password.changed")
    assert (changed.metadata, changed.subject_id) == ({"via": "email"}, person.pk)


@pytest.mark.django_db(transaction=True)
def test_the_owner_of_the_mailbox_learns_that_the_password_changed(
    box: Mailbox, owner: User, person: User
) -> None:
    client = visitor()
    assert log_in(client, "eva@x.org", PASSWORD)
    client.post("/account/password/", {"current": PASSWORD, **FORM})
    client.post("/recover/", {"email": "eva@x.org"})
    client.post(link(box, "/recover/"), FORM)

    subjects = [(to, read(message)[0]) for to, message in box.messages]
    assert subjects.count(("eva@x.org", "Tu contraseña ha cambiado")) == 2
    assert "http" not in read(box.messages[-1][1])[1]
    box.messages.clear()

    # Quien la fija por primera vez no la ha cambiado.
    _, token, _ = people.create(owner, "luis@x.org", "Luis")
    assert visitor().post(f"/recover/{token}/", FORM).status_code == 302
    assert not box.messages


def test_recovery_link_expires_and_stops_when_deactivated(box: Mailbox, person: User) -> None:
    client = visitor()
    client.post("/recover/", {"email": "eva@x.org"})
    url = link(box, "/recover/")
    assert client.get(url).status_code == 200
    capabilities.deactivate(CATALOG[RECOVERY], CLI)
    assert client.get(url).status_code == 404
    capabilities.activate(CATALOG[RECOVERY], CLI)
    lifetime = RecoveryLink.objects.get().expires_at - timezone.now()
    assert timedelta(minutes=29) < lifetime <= timedelta(minutes=30)
    RecoveryLink.objects.update(expires_at=timezone.now())
    assert client.post(url, FORM).status_code == 404


def test_asking_does_not_cancel_the_link_an_owner_gave(box: Mailbox, owner: User) -> None:
    luis, token, _ = people.create(owner, "luis@x.org")
    client = visitor()
    client.post("/recover/", {"email": "luis@x.org"})

    assert client.get(f"/recover/{token}/").status_code == 200
    assert client.post(link(box, "/recover/"), FORM).status_code == 302
    luis.refresh_from_db()
    assert luis.status == User.Status.ACTIVE
    # Ya hay contraseña: el otro sobra.
    assert not PasswordLink.objects.exists()


@pytest.mark.parametrize("status", [User.Status.SUSPENDED, User.Status.DELETED])
def test_recovery_does_not_write_to_closed_accounts(
    box: Mailbox, person: User, status: str
) -> None:
    User.objects.filter(pk=person.pk).update(status=status)
    visitor().post("/recover/", {"email": "eva@x.org"})

    assert not box.messages
    assert not RecoveryLink.objects.exists()


def test_links_ignore_the_host_of_the_request(box: Mailbox, person: User) -> None:
    visitor(HTTP_X_FORWARDED_HOST="malo.example").post("/recover/", {"email": "eva@x.org"})

    assert "malo.example" not in read(box.messages[-1][1])[1]
    link(box, "/recover/")


# Límites


def test_messages_to_an_address_are_limited(box: Mailbox, person: User) -> None:
    for email in ("eva@x.org", "nadie@x.org"):
        paths = ["/recover/", "/login/code/", "/signup/", "/recover/", "/recover/"]
        for path in paths:
            assert visitor().post(path, {"email": email}).status_code in {200, 302}
        blocked = visitor().post("/recover/", {"email": email})
        assert blocked.status_code == 429
        assert int(blocked["Retry-After"]) > 0
    assert sum(to == "eva@x.org" for to, _ in box.messages) == 5


def test_each_client_and_the_whole_instance_are_limited(
    box: Mailbox, monkeypatch: pytest.MonkeyPatch
) -> None:
    monkeypatch.setattr(services, "CLIENT_LIMIT", replace(services.CLIENT_LIMIT, attempts=2))

    def ask(path: str, email: str, address: str) -> int:
        return visitor(REMOTE_ADDR=address).post(path, {"email": email}).status_code

    assert [ask("/recover/", f"a{n}@x.org", "10.0.0.1") for n in range(3)] == [200, 200, 429]
    monkeypatch.setattr(services, "SIGNUP_LIMIT", replace(services.SIGNUP_LIMIT, attempts=2))
    found = [ask("/signup/", f"b{n}@x.org", f"10.0.1.{n}") for n in range(3)]
    assert found == [200, 200, 429]


# Verificación


def test_a_person_verifies_their_own_email(box: Mailbox, person: User) -> None:
    client = visitor()
    log_in(client, "eva@x.org", PASSWORD)
    assert "Sin verificar" in text(client.get("/account/"))
    client.post("/account/email/")
    url = link(box, "/account/email/")

    # Otra persona no lo verifica, y abrirlo no basta: lo haría un filtro de correo.
    other = visitor()
    log_in(other, "ana@x.org", PASSWORD)
    assert other.post(url).status_code == 404
    assert "Verificar tu correo" in text(client.get(url))
    person.refresh_from_db()
    assert person.email_verified_at is None

    assert client.post(url).status_code == 302
    assert "Verificado" in text(client.get("/account/"))
    assert client.post(url).status_code == 404
    assert AuditEvent.objects.get(action="email.verified").subject_id == person.pk
    # Ya verificado, no envía más.
    client.post("/account/email/")
    assert len(box.messages) == 1


# Cambiar el correo


CHANGE = "/account/email/change/"


def ask_change(box: Mailbox, email: str = "nueva@x.org") -> tuple[Client, str]:
    client = visitor()
    assert log_in(client, "eva@x.org", PASSWORD)
    assert "Hemos escrito al correo nuevo" in text(client.post(CHANGE, {"email": email}))
    return client, link(box, CHANGE)


def test_a_person_changes_their_email(box: Mailbox, person: User) -> None:
    before = person.pk
    # Alguien que lee el correo anterior entró con un código y pidió además recuperarla.
    intruder, sent = ask_code(box)
    verified("eva@x.org")
    intruder.post("/login/code/enter/", {"code": sent})
    assert intruder.get("/account/").status_code == 200
    client, url = ask_change(box)
    visitor().post("/recover/", {"email": "eva@x.org"})
    recovery = link(box, "/recover/")

    # Nada cambia hasta confirmarlo, ni basta con abrirlo o con tener el enlace.
    page = text(client.get(url))
    assert "eva@x.org" in page
    assert "nueva@x.org" in page
    other = visitor()
    log_in(other, "ana@x.org", PASSWORD)
    assert other.post(url).status_code == 404
    assert visitor().post(url)["Location"].startswith("/login/")
    person.refresh_from_db()
    assert person.email == "eva@x.org"
    assert export(person)["account"]["requested_email"] == "nueva@x.org"

    assert client.post(url).status_code == 302
    person.refresh_from_db()
    assert (person.pk, person.email) == (before, "nueva@x.org")
    assert person.email_verified_at is not None
    assert "nueva@x.org" in text(client.get("/account/"))
    assert client.post(url).status_code == 404
    # Lo que se consiguió con el anterior ya no sirve, y su dueño lo sabe sin leer el nuevo.
    assert intruder.get("/account/").status_code == 302
    assert visitor().get(recovery).status_code == 404
    recipients, message = box.messages[-1]
    assert "eva@x.org" in str(recipients)
    assert "nueva@x.org" not in read(message)[1]
    assert not log_in(visitor(), "eva@x.org", PASSWORD)
    assert log_in(visitor(), "nueva@x.org", PASSWORD)
    event = AuditEvent.objects.get(action="email.changed")
    assert event.subject_id == before
    assert "@" not in str(event.metadata)


def test_changing_to_a_taken_email_is_told_only_by_email(box: Mailbox, person: User) -> None:
    client = visitor()
    log_in(client, "eva@x.org", PASSWORD)
    free = neutral(client.post(CHANGE, {"email": "nadie@x.org"}))
    taken = neutral(client.post(CHANGE, {"email": "ana@x.org"}))
    assert free == taken
    assert "ya tiene la suya" in read(box.messages[-1][1])[1]
    assert EmailChangeLink.objects.get().email == "nadie@x.org"
    assert "Ya es el de tu cuenta" in text(client.post(CHANGE, {"email": "EVA@x.org"}))


def test_an_email_taken_meanwhile_is_not_stolen(box: Mailbox, person: User) -> None:
    client, url = ask_change(box)
    User.objects.create_user("nueva@x.org", PASSWORD, status=User.Status.ACTIVE)
    assert client.post(url).status_code == 404
    person.refresh_from_db()
    assert person.email == "eva@x.org"
    assert not AuditEvent.objects.filter(action="email.changed").exists()


def test_changing_needs_a_recent_password_and_the_link_ends(box: Mailbox, person: User) -> None:
    client, url = ask_change(box)
    session = client.session
    session[AUTHENTICATED_AT] = int(timezone.now().timestamp()) - 3600
    session.save()
    sent = len(box.messages)
    assert "Contraseña" in text(client.post(CHANGE, {"email": "otra@x.org"}))
    assert len(box.messages) == sent
    EmailChangeLink.objects.update(expires_at=timezone.now())
    assert client.post(url).status_code == 404

    # Quien recupera la cuenta anula el cambio que otro dejara pedido.
    client, url = ask_change(box)
    visitor().post("/recover/", {"email": "eva@x.org"})
    visitor().post(link(box, "/recover/"), FORM)
    assert not EmailChangeLink.objects.exists()


def test_changes_requested_are_limited(box: Mailbox, person: User) -> None:
    client = visitor()
    log_in(client, "eva@x.org", PASSWORD)
    for _ in range(5):
        assert client.post(CHANGE, {"email": "nueva@x.org"}).status_code == 200
    response = client.post(CHANGE, {"email": "nueva@x.org"})
    assert response.status_code == 429
    assert response["Retry-After"]


# Registro


def test_signing_up_needs_the_mailbox_and_gives_no_role(box: Mailbox) -> None:
    client = visitor()
    client.post("/signup/", {"email": " Luis@X.org ", "password": NEW, "is_superuser": "1"})
    # Hasta demostrar que recibe el correo no hay cuenta.
    assert not User.objects.filter(email="luis@x.org").exists()
    url = link(box, "/signup/")
    weak = client.post(url, {"password": "corta", "password_again": "corta"})
    assert weak.status_code == 200
    assert SignupLink.objects.exists()

    extra = {"email": "otro@x.org", "is_superuser": "1", "status": "invited", "role": "org.owner"}
    assert client.post(url, {"display_name": "Luis", **FORM, **extra})["Location"] == "/login/"

    luis = User.objects.get(email="luis@x.org")
    assert (luis.status, luis.is_superuser, luis.display_name) == ("active", False, "Luis")
    assert luis.email_verified_at
    assert not RoleAssignment.objects.across_organizations().filter(user=luis).exists()
    home = Organization.objects.get(is_default=True)
    assert Membership.objects.in_organization(home).filter(user=luis, status="active").exists()
    assert client.get(url).status_code == 404
    assert "_auth_user_id" not in client.session
    assert log_in(client, "luis@x.org", NEW)
    assert client.get("/console/").status_code == 404
    created = AuditEvent.objects.get(action="user.created", subject_id=luis.pk)
    assert (created.actor_type, created.metadata) == ("anonymous", {"via": "signup"})


def test_who_has_an_account_is_told_only_by_email(box: Mailbox, person: User) -> None:
    visitor().post("/signup/", {"email": "eva@x.org"})

    subject, body = read(box.messages[-1][1])
    assert subject == "Ya tienes una cuenta"
    assert f"{ORIGIN}/recover/" in body
    assert not SignupLink.objects.exists()


def test_an_account_created_meanwhile_is_not_touched(box: Mailbox, owner: User) -> None:
    client = visitor()
    client.post("/signup/", {"email": "luis@x.org"})
    luis, _, _ = people.create(owner, "luis@x.org", "Luis")

    assert client.post(link(box, "/signup/"), FORM).status_code == 404
    luis.refresh_from_db()
    assert (luis.status, luis.has_usable_password()) == ("invited", False)


# Código


def verified(email: str) -> None:
    User.objects.filter(email=email).update(email_verified_at=timezone.now())


def ask_code(box: Mailbox, email: str = "eva@x.org", target: str = "/") -> tuple[Client, str]:
    client = visitor()
    response = client.post("/login/code/", {"email": email, "next": target})
    assert response["Location"] == "/login/code/enter/"
    return client, code_in(box)


def test_entering_with_a_code(box: Mailbox, person: User) -> None:
    verified("eva@x.org")
    client, code = ask_code(box, target="/account/")
    assert code not in read(box.messages[-1][1])[0]
    plain = code.replace(" ", "")
    assert plain not in str(list(LoginCode.objects.values()))
    anonymous = client.session.session_key

    # En otro navegador no sirve, aunque también haya pedido uno.
    other, _ = ask_code(box)
    assert "no es correcto" in text(other.post("/login/code/enter/", {"code": code}))

    assert client.post("/login/code/enter/", {"code": code})["Location"] == "/account/"
    assert client.get("/account/").status_code == 200
    assert not Session.objects.filter(pk=anonymous).exists()
    started = AuditEvent.objects.get(action="session.started", outcome="success")
    assert started.metadata == {"via": "email_code"}
    assert LoginCode.objects.count() == 1


def prepared_by_another(user: User) -> Client:
    """Alguien creó la cuenta con un correo ajeno y dejó otras formas de entrar."""
    intruder = visitor()
    assert log_in(intruder, user.email, PASSWORD)
    Authenticator.objects.create(user=user, type=Authenticator.Type.WEBAUTHN, data={})
    SocialAccount.objects.create(user=user, provider="google", uid="intruso")
    return intruder


def assert_only_the_mailbox_owner_enters(user: User, intruder: Client) -> None:
    assert intruder.get("/account/").status_code == 302
    assert not log_in(visitor(), user.email, PASSWORD)
    assert not Authenticator.objects.filter(user=user, type="webauthn").exists()
    assert not SocialAccount.objects.filter(user=user).exists()
    assert log_in(visitor(), user.email, NEW)
    user.refresh_from_db()
    assert user.email_verified_at
    removed = AuditEvent.objects.filter(action__in=("passkey.removed", "external.unlinked"))
    assert removed.count() == 2


def test_the_first_code_takes_the_account_from_who_prepared_it(box: Mailbox, person: User) -> None:
    # Sin la recuperación activa: el enlace lo da el código.
    capabilities.deactivate(CATALOG[RECOVERY], CLI)
    intruder = prepared_by_another(person)
    client, code = ask_code(box)

    url = client.post("/login/code/enter/", {"code": code})["Location"]
    assert url.startswith("/recover/")
    # Hasta fijarla no entra, ni el intruso gana un correo verificado.
    assert "_auth_user_id" not in client.session
    person.refresh_from_db()
    assert person.email_verified_at is None
    assert visitor().get(url).status_code == 404
    assert "Es la primera vez" in text(client.get(url))

    assert client.post(url, FORM)["Location"] == "/login/"
    assert client.get(url).status_code == 404
    assert_only_the_mailbox_owner_enters(person, intruder)
    # Desde entonces el código entra directamente.
    client, code = ask_code(box)
    assert client.post("/login/code/enter/", {"code": code})["Location"] == "/"


def test_the_first_recovery_takes_it_too(box: Mailbox, person: User) -> None:
    intruder = prepared_by_another(person)
    client = visitor()
    client.post("/recover/", {"email": "eva@x.org"})
    client.post(link(box, "/recover/"), FORM)

    assert_only_the_mailbox_owner_enters(person, intruder)


def test_recovery_keeps_the_passkeys_of_a_verified_account(box: Mailbox, person: User) -> None:
    verified("eva@x.org")
    prepared_by_another(person)
    visitor().post("/recover/", {"email": "eva@x.org"})
    visitor().post(link(box, "/recover/"), FORM)

    assert Authenticator.objects.filter(user=person).exists()
    assert SocialAccount.objects.filter(user=person).exists()


def test_the_first_code_does_not_remove_the_second_factor(box: Mailbox, person: User) -> None:
    Authenticator.objects.create(user=person, type=Authenticator.Type.TOTP, data={})
    client, code = ask_code(box)
    client.post(client.post("/login/code/enter/", {"code": code})["Location"], FORM)

    assert not log_in(client, "eva@x.org", NEW)
    assert client.get("/login/second-factor/").status_code == 200


def test_the_first_code_of_who_has_only_the_mailbox_enters(box: Mailbox, person: User) -> None:
    person.set_unusable_password()
    person.save()
    client, code = ask_code(box, target="/account/")

    assert client.post("/login/code/enter/", {"code": code})["Location"] == "/account/"
    person.refresh_from_db()
    assert person.email_verified_at


def test_a_code_works_once_and_briefly(box: Mailbox, person: User) -> None:
    verified("eva@x.org")
    client, code = ask_code(box)
    cookies = client.cookies["kroniam_session"].value
    assert client.post("/login/code/enter/", {"code": code}).status_code == 302
    again = visitor()
    again.cookies["kroniam_session"] = cookies
    assert again.post("/login/code/enter/", {"code": code})["Location"] == "/login/code/"

    client, code = ask_code(box)
    LoginCode.objects.update(expires_at=timezone.now())
    assert "ha caducado" in text(client.post("/login/code/enter/", {"code": code}))
    client, code = ask_code(box)
    User.objects.filter(pk=person.pk).update(status=User.Status.SUSPENDED)
    assert "ha caducado" in text(client.post("/login/code/enter/", {"code": code}))
    assert "_auth_user_id" not in client.session


def test_guesses_are_limited(box: Mailbox, person: User) -> None:
    client, code = ask_code(box)
    for _ in range(5):
        page = client.post("/login/code/enter/", {"code": "0000 0000 0"})
        assert "no es correcto" in text(page)
    blocked = client.post("/login/code/enter/", {"code": code})
    assert blocked.status_code == 429
    assert "_auth_user_id" not in client.session


def test_a_code_does_not_replace_the_password_where_it_is_asked(box: Mailbox, owner: User) -> None:
    verified("ana@x.org")
    client, code = ask_code(box, "ana@x.org")
    client.post("/login/code/enter/", {"code": code})
    url = "/console/capabilities/signup/deactivate/"

    page = text(client.post(url))
    assert "Confirma que eres tú" in page
    assert capabilities.in_use(SIGNUP)
    client.post(url, {"confirm_password": PASSWORD, "confirm_method": "POST"})
    assert "Confirma que eres tú" not in text(client.post(url))


def test_a_new_password_cancels_codes(box: Mailbox, person: User) -> None:
    client, code = ask_code(box)
    visitor().post("/recover/", {"email": "eva@x.org"})
    visitor().post(link(box, "/recover/"), FORM)

    assert "no es correcto" in text(client.post("/login/code/enter/", {"code": code}))


# Envío


def test_a_failure_in_use_is_shown_and_clears_itself(box: Mailbox, person: User) -> None:
    box.refuse = "MAIL"
    assert visitor().post("/recover/", {"email": "eva@x.org"}).status_code == 200
    assert capabilities.status(EMAIL).state is State.FAILING
    # Que rechace a un destinatario no dice nada de la configuración.
    box.refuse = ""
    visitor().post("/recover/", {"email": "eva@x.org"})
    assert capabilities.status(EMAIL).state is State.ACTIVE
    box.refuse = "RCPT"
    visitor().post("/recover/", {"email": "eva@x.org"})
    assert capabilities.status(EMAIL).state is State.ACTIVE


def test_background_work_does_not_block_nor_fail(
    caplog: pytest.LogCaptureFixture, monkeypatch: pytest.MonkeyPatch
) -> None:
    monkeypatch.undo()
    release, done = threading.Event(), threading.Event()

    def broken() -> None:
        release.wait(10)
        raise ValueError("eva@x.org")

    background.run(broken)
    background.run(done.set)
    assert done.wait(10)
    release.set()
    for _ in range(100):
        if caplog.records:
            break
        threading.Event().wait(0.05)
    assert "ValueError" in caplog.text
    assert "eva@x.org" not in caplog.text


def test_maintenance_forgets_what_expired(box: Mailbox, person: User) -> None:
    ask_code(box)
    visitor().post("/recover/", {"email": "eva@x.org"})
    visitor().post("/signup/", {"email": "luis@x.org"})
    services._send_verification(person)
    maintenance.run()
    services._send_change(person, "nueva@x.org")
    kept = (RecoveryLink, SignupLink, LoginCode, VerificationLink, EmailChangeLink)
    assert all(model._base_manager.exists() for model in kept)
    for model in EXPIRING:
        model._base_manager.update(expires_at=timezone.now())

    assert maintenance.run().links == 5
    assert not any(model._base_manager.exists() for model in EXPIRING)


@pytest.mark.django_db(transaction=True)
def test_used_at_once_only_one_works(box: Mailbox, person: User) -> None:
    verified("eva@x.org")
    visitor().post("/signup/", {"email": "luis@x.org"})
    token = link(box, "/signup/").split("/")[2]
    code = f"""
try:
    services.sign_up({token!r}, "", {NEW!r})
    print("bien")
except InvalidLinkError:
    print("no")
"""
    imports = """
from accounts.services import InvalidLinkError
from email_access import services
"""
    assert sorted("".join(run_together(imports, code, 4)).split()) == ["bien", "no", "no", "no"]
    assert User.objects.filter(email="luis@x.org").count() == 1

    client, sent = ask_code(box)
    cookie = client.cookies["kroniam_session"].value
    code = f"""
settings.KRONIAM = replace(settings.KRONIAM, public_url={ORIGIN!r})
settings.ALLOWED_HOSTS = ["*"]
client = Client(HTTP_HOST="id.example.org", HTTP_X_FORWARDED_PROTO="https")
client.cookies["kroniam_session"] = {cookie!r}
response = client.post("/login/code/enter/", {{"code": {sent!r}}})
print(response.status_code, response.get("Location"))
"""
    outputs = run_together("from django.test import Client\n", code, 4)
    # Cada proceso escribe además su registro.
    assert sum(output.splitlines()[-1] == "302 /" for output in outputs) == 1, outputs
