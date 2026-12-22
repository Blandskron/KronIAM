"""Segundo factor (T4-05) y prevención de bloqueo (T4-11)."""

import time
from collections.abc import Iterator
from dataclasses import replace
from io import StringIO
from typing import Any

import pytest
from allauth.mfa.models import Authenticator
from authenticator import body, code, enroll, forget_uses, secret_in
from conftest import PASSWORD
from django.core.management import call_command
from django.core.management.base import CommandError
from django.test import Client
from oauth2_provider.models import AccessToken, RefreshToken
from oauth2_provider.settings import oauth2_settings
from processes import run_together
from pytest_django import Settings
from relying import ISSUER, App, claims_of, params_of

from accounts import second_factor, services
from accounts.models import TotpUse, User
from accounts.sessions import AUTHENTICATED_AT, SECOND_FACTOR
from audit.models import AuditEvent
from audit.services import CLI
from authorization import people
from capabilities import services as capabilities
from capabilities.catalog import CATALOG
from capabilities.catalog import SECOND_FACTOR as REQUIRED
from core import limits
from organizations.models import Membership, Organization

pytestmark = pytest.mark.django_db
NEW = "otra frase larga y distinta"


@pytest.fixture
def browser(person: User) -> Client:
    client = Client()
    assert log_in(client).url == "/"
    return client


@pytest.fixture
def provider(owner: User, settings: Settings) -> Iterator[None]:
    settings.KRONIAM = replace(settings.KRONIAM, public_url=ISSUER)
    oauth2_settings.reload()
    yield
    oauth2_settings.reload()


def log_in(client: Client, target: str = "/", password: str = PASSWORD) -> Any:
    return client.post("/login/", {"email": "eva@x.org", "password": password, "next": target})


def inside(client: Client) -> bool:
    return "_auth_user_id" in client.session


def give(client: Client, value: str) -> Any:
    return client.post("/login/second-factor/", {"code": value})


def make_mandatory() -> None:
    capabilities.add(CATALOG[REQUIRED], CLI)
    capabilities.activate(CATALOG[REQUIRED], CLI)


# Activarlo


def test_enrolling_asks_for_the_password_and_closes_the_others(
    browser: Client, person: User
) -> None:
    other = Client()
    log_in(other)
    session = browser.session
    session[AUTHENTICATED_AT] = int(time.time()) - 3600
    session.save()
    assert "Confirma que eres tú" in body(browser.get("/account/second-factor/"))
    browser.post("/account/second-factor/", {"confirm_password": PASSWORD, "confirm_method": "GET"})

    page = browser.get("/account/second-factor/")
    secret = secret_in(page)
    assert 'src="data:image/svg+xml;base64,' in body(page)
    # Un código malo no activa nada, y el secreto sigue siendo el que ya escaneó.
    wrong = browser.post("/account/second-factor/", {"code": "000000"})
    assert "No coincide" in body(wrong)
    assert secret_in(wrong) == secret
    assert not second_factor.enabled(person)

    enroll(browser)
    assert second_factor.enabled(person)
    assert inside(browser)
    assert other.get("/account/").status_code == 302
    page = browser.get("/account/")
    assert "Te quedan 10 códigos" in body(page)
    assert AuditEvent.objects.filter(action="second_factor.enabled", subject_id=person.pk).exists()


def test_secrets_are_encrypted_everywhere(browser: Client, person: User) -> None:
    secret = secret_in(browser.get("/account/second-factor/"))
    assert secret not in str(dict(browser.session.items()))
    secret, codes = enroll(browser)
    stored = str(list(Authenticator.objects.values_list("data", flat=True)))
    assert secret not in stored
    assert codes[0].replace(" ", "") not in stored
    assert str(list(AuditEvent.objects.values_list("metadata", flat=True))).count(secret) == 0


# Entrar


def test_the_password_alone_does_not_open_a_session(browser: Client, person: User) -> None:
    secret, _ = enroll(browser)
    forget_uses(person)
    client = Client()

    assert log_in(client, "/account/").url == "/login/second-factor/"
    assert not inside(client)
    assert client.get("/account/").status_code == 302
    assert "no es correcto" in body(give(client, "000000"))
    failed = AuditEvent.objects.filter(action="session.started", outcome="failure").last()
    assert failed
    assert failed.metadata == {"reason": "second_factor"}

    assert give(client, code(secret)).url == "/account/"
    assert inside(client)
    assert client.session[SECOND_FACTOR] is True


def test_a_code_is_worth_once(browser: Client, person: User) -> None:
    secret, _ = enroll(browser)
    first, second = Client(), Client()
    log_in(first)
    # El que se usó para activarlo tampoco vale.
    assert "ya se ha usado" in body(give(first, code(secret)))
    forget_uses(person)
    value = code(secret)
    give(first, value)
    assert inside(first)
    log_in(second)
    assert "ya se ha usado" in body(give(second, value))
    # Tampoco el de antes, que por hora aún sería bueno.
    assert "ya se ha usado" in body(give(second, code(secret, -1)))
    give(second, code(secret, 1))
    assert inside(second)


def test_recovery_codes_are_worth_once(browser: Client, person: User) -> None:
    _, codes = enroll(browser)
    first, second = Client(), Client()
    log_in(first)
    give(first, codes[3])
    assert inside(first)
    assert "Te quedan 9" in body(first.get("/account/"))
    log_in(second)
    assert "ya se ha usado" in body(give(second, codes[3]))
    give(second, codes[4].replace(" ", ""))
    assert inside(second)


def test_guessing_is_limited_and_does_not_count_after_success(
    browser: Client, person: User
) -> None:
    secret, _ = enroll(browser)
    forget_uses(person)
    client = Client()
    log_in(client)
    for _ in range(5):
        assert give(client, "000000").status_code == 200
    blocked = give(client, code(secret))
    assert blocked.status_code == 429
    assert int(blocked["Retry-After"]) > 0
    assert not inside(client)


def test_the_pending_login_expires_and_follows_the_password(browser: Client, person: User) -> None:
    secret, _ = enroll(browser)
    forget_uses(person)
    client = Client()
    assert client.get("/login/second-factor/")["Location"] == "/login/"
    log_in(client)
    session = client.session
    session[services.PENDING] = session[services.PENDING] | {"at": time.time() - 601}
    session.save()
    assert give(client, code(secret))["Location"] == "/login/"

    log_in(client)
    person.set_password(NEW)
    person.save()
    assert give(client, code(secret))["Location"] == "/login/"
    log_in(client, password=NEW)
    User.objects.filter(pk=person.pk).update(status=User.Status.SUSPENDED)
    assert give(client, code(secret))["Location"] == "/login/"
    assert not inside(client)


def test_sensitive_operations_ask_for_both(browser: Client, person: User) -> None:
    secret, _ = enroll(browser)
    forget_uses(person)
    session = browser.session
    session[AUTHENTICATED_AT] = int(time.time()) - 3600
    session.save()
    form = {"confirm_password": PASSWORD, "confirm_method": "POST"}

    page = browser.post("/account/second-factor/remove/")
    assert "Código de tu aplicación" in body(page)
    browser.post("/account/second-factor/remove/", form | {"confirm_code": "000000"})
    assert second_factor.enabled(person)
    browser.post("/account/second-factor/remove/", form | {"confirm_code": code(secret)})
    assert not second_factor.enabled(person)
    assert not TotpUse.objects.exists()


def test_renewing_the_codes_replaces_them(browser: Client, person: User) -> None:
    _, old = enroll(browser)
    page = body(browser.post("/account/second-factor/codes/"))
    assert old[0] not in page
    client = Client()
    log_in(client)
    give(client, old[0])
    assert not inside(client)


def test_changing_the_password_keeps_the_factor_and_its_time(browser: Client) -> None:
    enroll(browser)
    session = browser.session
    session[AUTHENTICATED_AT] = then = int(time.time()) - 60
    session.save()
    browser.post(
        "/account/password/", {"current": PASSWORD, "password": NEW, "password_again": NEW}
    )
    assert browser.session[SECOND_FACTOR] is True
    assert browser.session[AUTHENTICATED_AT] == then


# Obligatorio


def test_mandatory_reaches_open_sessions_without_locking_anyone(
    browser: Client, person: User
) -> None:
    assert browser.get("/account/").status_code == 200
    make_mandatory()

    asked = browser.get("/account/?x=1")
    assert asked["Location"] == "/account/second-factor/?next=%2Faccount%2F%3Fx%3D1"
    assert browser.post("/account/")["Location"] == "/account/second-factor/?next=%2F"
    api = browser.get("/api/v1/me/")
    assert (api.status_code, api.json()["code"]) == (403, "second_factor_required")
    page = browser.get(asked["Location"])
    assert "Quien administra KronIAM lo exige" in body(page)
    answer = {"code": code(secret_in(page)), "next": "/account/?x=1"}
    assert 'href="/account/?x=1"' in body(browser.post("/account/second-factor/", answer))
    assert browser.get("/account/").status_code == 200
    assert browser.post("/logout/").status_code == 302


def test_mandatory_covers_console_and_django_admin(owner_client: Client) -> None:
    session = owner_client.session
    session[AUTHENTICATED_AT] = int(time.time())
    session.save()
    assert owner_client.get("/django-admin/").status_code == 200
    make_mandatory()
    for path in ("/console/", "/django-admin/"):
        assert owner_client.get(path)["Location"].startswith("/account/second-factor/")


# Lo que ven las aplicaciones


@pytest.fixture
def app(provider: None, owner: User, person: User) -> App:
    Membership.objects.create(
        user=person,
        organization=Organization.objects.get(is_default=True),
        status=Membership.Status.ACTIVE,
    )
    return App.create(owner, person)


def test_the_id_token_says_how_they_entered(app: App, person: User) -> None:
    _, claims = claims_of(app.tokens()["id_token"])
    assert (claims["amr"], claims["acr"]) == (["pwd"], "1")
    session = app.browser.session
    session[AUTHENTICATED_AT] = int(time.time())
    session.save()
    enroll(app.browser)
    _, claims = claims_of(app.tokens()["id_token"])
    assert (claims["amr"], claims["acr"]) == (["pwd", "otp", "mfa"], "2")


def test_applications_wait_for_the_mandatory_factor(app: App) -> None:
    make_mandatory()
    assert app.ask()["Location"].startswith("/account/second-factor/?next=%2Foauth%2Fauthorize")
    # En silencio se responde a la aplicación, sin enseñar una página.
    assert params_of(app.ask(prompt="none"))["error"] == "login_required"


def test_losing_it_and_recovering_revokes_everything(app: App, owner: User, person: User) -> None:
    session = app.browser.session
    session[AUTHENTICATED_AT] = int(time.time())
    session.save()
    enroll(app.browser)
    tokens = app.tokens(scope="openid")
    assert app.userinfo(tokens["access_token"]).status_code == 200

    people.remove_second_factor(owner, person)
    assert not second_factor.enabled(person)
    assert app.userinfo(tokens["access_token"]).status_code == 401
    assert not AccessToken.objects.filter(user=person).exists()
    assert not RefreshToken.objects.filter(user=person, revoked=None).exists()
    assert not inside(app.browser) or app.browser.get("/account/").status_code == 302
    with pytest.raises(people.NoSecondFactorError):
        people.remove_second_factor(owner, person)
    with pytest.raises(people.OwnAccountError):
        people.remove_second_factor(owner, owner)


def test_a_new_password_by_link_revokes_tokens_but_not_the_factor(
    app: App, owner: User, person: User
) -> None:
    session = app.browser.session
    session[AUTHENTICATED_AT] = int(time.time())
    session.save()
    enroll(app.browser)
    access = app.tokens()["access_token"]
    token, _ = people.issue_link(owner, person)
    Client().post(f"/recover/{token}/", {"password": NEW, "password_again": NEW})
    assert app.userinfo(access).status_code == 401
    client = Client()
    assert log_in(client, password=NEW).url == "/login/second-factor/"


# Desde la consola y el servidor


def test_the_console_asks_before_removing_it(
    owner_client: Client, browser: Client, person: User
) -> None:
    session = owner_client.session
    session[AUTHENTICATED_AT] = int(time.time())
    session.save()
    enroll(browser)
    page = f"/console/people/{person.pk}/"
    assert "Retirar su segundo factor" in body(owner_client.get(page))
    question = owner_client.post(f"{page}second-factor/remove/")
    assert "Comprueba antes" in body(question)
    assert second_factor.enabled(person)
    owner_client.post(f"{page}second-factor/remove/", {"confirmed": "1"})
    assert not second_factor.enabled(person)
    assert "Retirar su segundo factor" not in body(owner_client.get(page))


def test_deleting_someone_forgets_it(browser: Client, owner: User, person: User) -> None:
    enroll(browser)
    people.delete(owner, person)
    assert not Authenticator.objects.exists()
    assert not TotpUse.objects.exists()


def test_restore_local_gives_an_owner_a_way_in(owner_client: Client, owner: User) -> None:
    session = owner_client.session
    session[AUTHENTICATED_AT] = int(time.time())
    session.save()
    enroll(owner_client)
    make_mandatory()
    out = StringIO()
    call_command("auth", "restore-local", "--email", "ana@x.org", stdout=out, stderr=StringIO())
    assert not second_factor.enabled(owner)
    assert owner_client.get("/console/").status_code == 302

    client = Client()
    client.post(out.getvalue().strip(), {"password": NEW, "password_again": NEW})
    client.post("/login/", {"email": "ana@x.org", "password": NEW})
    # Entra, y lo obligatorio se le pide como a cualquiera.
    assert client.get("/console/")["Location"].startswith("/account/second-factor/")
    client_secret, _ = enroll(client)
    assert client_secret
    assert client.get("/console/").status_code == 200


def test_restore_local_is_only_for_owners(person: User) -> None:
    with pytest.raises(CommandError, match="propietario"):
        call_command("auth", "restore-local", "--email", "eva@x.org")


def test_the_last_owner_who_can_enter_stays(owner: User) -> None:
    """Otro propietario que no puede entrar no cuenta."""
    other = User.objects.create_user("otra@x.org", status=User.Status.ACTIVE)
    people.assign_role(owner, other, "platform.owner")
    own = people.assignments(owner, owner).get(role__code="platform.owner")
    with pytest.raises(people.LastOwnerError):
        people.revoke_role(owner, owner, own.pk)
    other.set_password(NEW)
    other.save()
    people.revoke_role(owner, owner, own.pk)


# A la vez, en procesos distintos


GIVE = """
from accounts import second_factor
from accounts.models import User
try:
    second_factor.check(User.objects.get(email="eva@x.org"), {value!r})
    print("OK")
except second_factor.WrongCodeError:
    print("NO")
"""


@pytest.mark.django_db(transaction=True)
def test_a_code_used_at_once_works_in_one_process(person: User) -> None:
    client = Client()
    log_in(client)
    secret, codes = enroll(client)
    forget_uses(person)
    # El siguiente: sigue valiendo aunque los procesos tarden en arrancar.
    for value in (code(secret, 1), codes[0].replace(" ", "")):
        outputs = run_together("", GIVE.format(value=value), 4)
        assert sorted(output.split()[-1] for output in outputs) == ["NO", "NO", "NO", "OK"]
        # Los fallos que llegan después del acierto cuentan para la vuelta siguiente.
        limits.reset(second_factor.LIMIT, str(person.pk))
