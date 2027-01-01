"""Entrar, registrarse, recuperar la cuenta y salir desde un front propio, sin sus páginas."""

import json
from dataclasses import replace
from typing import Any
from urllib.parse import parse_qs, urlsplit

import pytest
from authenticator import code, forget_uses
from conftest import PASSWORD
from django.test import Client
from front import Front
from passkey_device import Device
from pytest_django import Settings
from relying import CALLBACK, App, params_of
from smtp_box import Mailbox
from test_email_access import BROWSER, NEW, ORIGIN, box, code_in, link, turn_on
from test_social_access import Google, active, come_back, google, link_to, query

from accounts.models import User
from accounts.sessions import AUTHENTICATED_AT
from api import entering
from api.errors import CODES
from api.external import RETURN
from applications.services import set_first_party
from audit.models import AuditEvent
from audit.services import CLI
from authorization import organizations, people
from capabilities import services as capabilities
from capabilities.catalog import CATALOG, INVITATIONS, PASSKEYS, SECOND_FACTOR
from invitations import services as invitations
from organizations.models import Membership, Organization
from social_access import flow, views

__all__ = ["active", "box", "google"]
pytestmark = pytest.mark.django_db
EVA = {"email": "eva@x.org", "password": PASSWORD}


@pytest.fixture(autouse=True)
def trusted(settings: Settings) -> None:
    """Como al arrancar con ``KRONIAM_PUBLIC_URL``."""
    settings.CSRF_TRUSTED_ORIGINS = [ORIGIN]


@pytest.fixture
def front(person: User) -> Front:
    return Front()


@pytest.fixture
def secure(settings: Settings, person: User) -> Front:
    """Con dirección pública, como en producción."""
    settings.KRONIAM = replace(settings.KRONIAM, public_url=ORIGIN)
    settings.ALLOWED_HOSTS = ["*"]
    return visitor()


def visitor() -> Front:
    return Front(**BROWSER, HTTP_ORIGIN=ORIGIN)


# Entrar y salir


def test_from_nothing_to_a_session_and_out(front: Front) -> None:
    start = front.get("auth/")
    assert start["status"] == "anonymous"
    assert start["methods"] == {
        **{"password": True, "passkey": False, "login_code": False},
        **{"signup": False, "recovery": False},
    }
    assert front.refused("get", "me/", status=401) == "not_authenticated"

    # El correo se admite como lo escriba la persona.
    inside = front.post("auth/login/", {"email": " EVA@x.org ", "password": PASSWORD})

    assert inside["status"] == "authenticated"
    assert inside["csrf_token"] != start["csrf_token"]
    me = front.get("me/")
    assert (me["email"], me["permissions"], me["second_factor"]) == ("eva@x.org", [], False)
    cookie = front.http.cookies["kroniam_session"]
    assert (cookie["httponly"], cookie["samesite"]) == (True, "Lax")
    assert front.post("auth/logout/")["status"] == "anonymous"
    assert front.refused("get", "me/", status=401) == "not_authenticated"
    # Salir dos veces no es un error.
    assert front.post("auth/logout/")["status"] == "anonymous"
    done = AuditEvent.objects.filter(subject_id=User.objects.get(email="eva@x.org").pk)
    assert [e.action for e in done.order_by("id")] == ["session.started", "session.ended"]


@pytest.mark.parametrize("email", ["eva@x.org", "nadie@x.org"])
def test_a_failure_does_not_say_if_there_is_an_account(front: Front, email: str) -> None:
    body = {"email": email, "password": "otra que no es la suya"}
    found = front.call("post", "auth/login/", body, status=401)
    assert found == {
        "code": "invalid_credentials",
        "detail": "El correo o la contraseña no son correctos.",
    }


def test_a_suspended_account_answers_like_an_unknown_one(front: Front, person: User) -> None:
    people.suspend(User.objects.get(email="ana@x.org"), person)
    assert front.refused("post", "auth/login/", EVA, status=401) == "invalid_credentials"


def test_attempts_are_limited_and_it_says_when_to_come_back(front: Front) -> None:
    body = {"email": "eva@x.org", "password": "otra que no es la suya"}
    for _ in range(10):
        front.post("auth/login/", body, status=401)
    # Ni con la buena.
    assert front.refused("post", "auth/login/", EVA, status=429) == "too_many_attempts"
    response = front.http.post(
        "/api/v1/auth/login/",
        json.dumps(EVA),
        content_type="application/json",
        headers={"X-CSRFToken": front.token},
    )
    assert 0 < int(response["Retry-After"]) <= 15 * 60


def test_two_people_never_share_a_browser(front: Front) -> None:
    front.post("auth/login/", EVA)
    ana = {"email": "ana@x.org", "password": PASSWORD}
    assert front.refused("post", "auth/login/", ana, status=409) == "already_authenticated"
    assert front.get("me/")["email"] == "eva@x.org"


def test_another_site_can_not_open_a_session_here(person: User) -> None:
    """Con la sesión de un atacante, lo que haga la víctima acabaría en la cuenta de él."""
    browser = Client(enforce_csrf_checks=True)
    for headers in ({}, {"X-CSRFToken": "x" * 64}):
        response = browser.post(
            "/api/v1/auth/login/", json.dumps(EVA), "application/json", headers=headers
        )
        assert response.status_code == 403
        assert response.json()["code"] == "csrf_failed"
    # Un formulario de otra página tampoco: solo se admite JSON.
    front = Front()
    front.get("auth/")
    sent = front.http.post("/api/v1/auth/login/", EVA, headers={"X-CSRFToken": front.token})
    assert (sent.status_code, sent.json()["code"]) == (415, "unsupported_media_type")
    assert "_auth_user_id" not in front.http.session


@pytest.mark.parametrize(
    ("body", "fields"),
    [
        ({}, {"email", "password"}),
        ({**EVA, "remember": True}, {"remember"}),
        ({**EVA, "\ud800": True}, {"\\ud800"}),
        ({"email": "no es un correo", "password": PASSWORD}, {"email"}),
        ({"email": "eva@x.org\0", "password": PASSWORD}, {"email"}),
        ({"email": ["eva@x.org"], "password": PASSWORD}, {"email"}),
        ({"email": "eva@x.org", "password": "x" * 1025}, {"password"}),
        ([], {"non_field_errors"}),
    ],
)
def test_a_wrong_body_says_which_field(front: Front, body: Any, fields: set[str]) -> None:
    found = front.post("auth/login/", body, status=400)
    assert (found["code"], set(found["fields"])) == ("invalid", fields)


def test_a_body_out_of_measure_is_not_read(front: Front) -> None:
    front.get("auth/")
    for data, status, found in (
        ("{", 400, "parse_error"),
        ("[" * 30_000, 400, "parse_error"),
        (json.dumps({"email": "x" * 70_000}), 413, "too_large"),
    ):
        response = front.http.post(
            "/api/v1/auth/login/",
            data,
            content_type="application/json",
            headers={"X-CSRFToken": front.token},
        )
        assert (response.status_code, response.json()["code"]) == (status, found)


def test_out_of_its_routes_an_error_has_the_same_shape(front: Front) -> None:
    nobody = "00000000-0000-0000-0000-000000000000"
    for method, path, extra, status, found in (
        ("GET", "nada/", {}, 404, "not_found"),
        ("GET", f"people/{nobody}/roles/%00/", {}, 404, "not_found"),
        # Una redirección convertiría el envío en un GET sin cuerpo.
        ("POST", "auth/login", {}, 404, "not_found"),
        ("GET", "auth/", {"host": "otro.example.org"}, 400, "bad_request"),
    ):
        response = front.http.generic(method, f"/api/v1/{path}", headers=extra)
        assert (response.status_code, response.json()["code"]) == (status, found)
    assert front.http.get("/api/v1/auth")["Location"] == "/api/v1/auth/"


def test_an_internal_failure_has_the_same_shape(
    front: Front, monkeypatch: pytest.MonkeyPatch
) -> None:
    def broken(_: object) -> None:
        raise RuntimeError

    monkeypatch.setattr(entering, "state", broken)
    front.http.raise_request_exception = False
    response = front.http.get("/api/v1/auth/")
    assert (response.status_code, response.json()["code"]) == (500, "error")
    # Con él se encuentra en los registros.
    assert response["X-Request-ID"]


def test_other_applications_enter_through_your_login_page(owner: User, secure: Front) -> None:
    """OpenID Connect y un front propio a la vez: ``/login/`` es la página del front."""
    app = App.create(owner, owner)
    set_first_party(owner, app.client.application, True)

    asked = secure.http.get("/oauth/authorize", app.query())
    there = urlsplit(asked["Location"])
    assert (asked.status_code, there.path) == (302, "/login/")
    secure.post("auth/login/", {"email": owner.email, "password": PASSWORD})

    # El front la lleva a ``next``, y ella vuelve a su aplicación.
    answer = secure.http.get(parse_qs(there.query)["next"][0])
    assert answer["Location"].startswith(CALLBACK)
    tokens = app.token(params_of(answer)["code"]).json()
    assert app.userinfo(tokens["access_token"]).json()["sub"] == str(owner.pk)


def test_every_page_of_yours_that_other_applications_need(
    owner: User, secure: Front, box: Mailbox
) -> None:
    """Las tres de la guía, siempre con un ``next`` de ``/oauth/``: el front no acepta otro."""
    app = App.create(owner, owner)
    set_first_party(owner, app.client.application, True)
    found = [
        secure.http.get("/oauth/authorize", app.query()),
        secure.http.get("/oauth/authorize", app.query(prompt="create")),
    ]
    secure.post("auth/login/", {"email": owner.email, "password": PASSWORD})
    home = Organization.objects.get(is_default=True)
    organizations.set_policies(owner, home, second_factor=True, max_login_age=None)
    found.append(secure.http.get("/oauth/authorize", app.query()))

    places = [urlsplit(answer["Location"]) for answer in found]
    assert [place.path for place in places] == ["/login/", "/signup/", "/account/second-factor/"]
    assert all(parse_qs(place.query)["next"][0].startswith("/oauth/") for place in places)


# Segundo factor


def test_the_second_factor_from_setup_to_login(front: Front, person: User) -> None:
    front.post("auth/login/", EVA)
    begun = front.post("me/second-factor/setup/")
    assert begun["image"].startswith("data:image/svg+xml;base64,")
    # Repetirlo no cambia el que la persona ya guardó.
    assert front.post("me/second-factor/setup/")["secret"] == begun["secret"]
    wrong = {"code": "000000"}
    assert front.refused("post", "me/second-factor/enable/", wrong, status=403) == "wrong_code"
    codes = front.post("me/second-factor/enable/", {"code": code(begun["secret"])})
    assert len(codes["recovery_codes"]) == 10
    assert front.get("me/")["recovery_codes_left"] == 10
    assert front.refused("post", "me/second-factor/setup/", status=409) == "already_enabled"
    front.post("auth/logout/")

    # La contraseña sola ya no abre nada.
    assert front.post("auth/login/", EVA)["status"] == "second_factor_required"
    assert front.get("auth/")["status"] == "second_factor_required"
    assert front.refused("get", "me/", status=401) == "not_authenticated"
    assert front.refused("post", "auth/second-factor/", wrong, status=401) == "wrong_code"
    forget_uses(person)
    done = front.post("auth/second-factor/", {"code": code(begun["secret"])})
    assert done["status"] == "authenticated"
    front.post("auth/logout/")

    # Un código de recuperación, una vez.
    recovery = {"code": codes["recovery_codes"][0]}
    front.post("auth/login/", EVA)
    front.post("auth/second-factor/", recovery)
    front.post("auth/logout/")
    front.post("auth/login/", EVA)
    assert front.refused("post", "auth/second-factor/", recovery, status=401) == "wrong_code"


def test_the_second_factor_does_not_wait_forever(front: Front) -> None:
    given = {"code": "123456"}
    assert front.refused("post", "auth/second-factor/", given, status=401) == "login_expired"


def test_a_mandatory_second_factor_only_leaves_to_set_it_up(front: Front, person: User) -> None:
    front.post("auth/login/", EVA)
    turn_on(SECOND_FACTOR)

    assert front.get("auth/")["status"] == "second_factor_setup_required"
    for path in ("me/", "me/sessions/", "system-roles/", "people/"):
        assert front.refused("get", path, status=403) == "second_factor_required"
    secret = front.post("me/second-factor/setup/")["secret"]
    front.post("me/second-factor/enable/", {"code": code(secret)})

    assert front.get("auth/")["status"] == "authenticated"
    assert front.get("me/")["email"] == "eva@x.org"


# Confirmar


def test_confirming_lets_the_same_request_through(front: Front) -> None:
    front.post("auth/login/", EVA)
    _later(front, 11 * 60)

    assert front.refused("post", "me/second-factor/setup/", status=403) == "confirmation_required"
    wrong = {"password": "otra que no es la suya"}
    assert front.refused("post", "auth/confirm/", wrong, status=403) == "wrong_password"
    before = front.http.session.session_key
    assert front.post("auth/confirm/", {"password": PASSWORD})["status"] == "authenticated"

    assert front.http.session.session_key != before
    assert front.post("me/second-factor/setup/")["secret"]


def test_confirming_asks_for_the_second_factor_too(front: Front, person: User) -> None:
    front.post("auth/login/", EVA)
    secret = front.post("me/second-factor/setup/")["secret"]
    front.post("me/second-factor/enable/", {"code": code(secret)})
    forget_uses(person)

    found = front.post("auth/confirm/", {"password": PASSWORD}, status=400)
    assert set(found["fields"]) == {"code"}
    wrong = {"password": PASSWORD, "code": "000000"}
    assert front.refused("post", "auth/confirm/", wrong, status=403) == "wrong_code"
    front.post("auth/confirm/", {"password": PASSWORD, "code": code(secret)})


def _later(front: Front, seconds: int) -> None:
    session = front.http.session
    session[AUTHENTICATED_AT] -= seconds
    session.save()


# Correo: registro, recuperación y código


def test_signing_up_without_leaving_the_front(box: Mailbox) -> None:
    front = visitor()
    assert front.get("auth/")["methods"]["signup"] is True
    front.post("auth/signup/", {"email": "Luis@x.org"}, status=202)
    token = link(box, "/signup/").split("/")[2]

    short = {"token": token, "password": "corta"}
    assert set(front.post("auth/signup/finish/", short, status=400)["fields"]) == {"password"}
    body = {"token": token, "password": NEW, "display_name": "Luis"}
    made = front.post("auth/signup/finish/", body, status=201)

    person = User.objects.get(email="luis@x.org")
    assert made == {"id": str(person.pk), "email": "luis@x.org"}
    assert person.email_verified_at is not None
    # No entra sola, y el enlace ya no sirve.
    assert front.get("auth/")["status"] == "anonymous"
    assert front.refused("post", "auth/signup/finish/", body, status=400) == "invalid_link"
    front.post("auth/login/", {"email": "luis@x.org", "password": NEW})
    me = front.get("me/")
    assert (me["display_name"], me["email_verified"], me["permissions"]) == ("Luis", True, [])
    assert [o["slug"] for o in me["organizations"]] == [Organization.objects.get().slug]


def test_asking_again_says_nothing_about_the_account(box: Mailbox, person: User) -> None:
    for path in ("auth/signup/", "auth/recovery/", "auth/code/"):
        for email in ("eva@x.org", "nadie@x.org"):
            assert visitor().post(path, {"email": email}, status=202) is None


def test_recovering_the_password(box: Mailbox, person: User) -> None:
    other = Front(person, **BROWSER, HTTP_ORIGIN=ORIGIN)
    front = visitor()
    front.post("auth/recovery/", {"email": "eva@x.org"}, status=202)
    token = link(box, "/recover/").split("/")[2]
    box.messages.clear()

    front.post("auth/password/", {"token": token, "password": NEW})

    used = {"token": token, "password": NEW}
    assert front.refused("post", "auth/password/", used, status=400) == "invalid_link"
    assert other.refused("get", "me/", status=401) == "not_authenticated"
    front.post("auth/login/", {"email": "eva@x.org", "password": NEW})


def test_the_link_an_administrator_gives(front: Front, owner: User) -> None:
    person, token, _ = people.create(owner, "luis@x.org", "Luis")
    front.post("auth/password/", {"token": token, "password": NEW})
    person.refresh_from_db()
    assert person.status == User.Status.ACTIVE
    front.post("auth/login/", {"email": "luis@x.org", "password": NEW})


def test_entering_with_a_code(box: Mailbox, person: User) -> None:
    User.objects.filter(pk=person.pk).update(email_verified_at=person.created_at)
    front = visitor()
    front.post("auth/code/", {"email": "eva@x.org"}, status=202)
    given = {"code": code_in(box)}
    # Solo en el navegador que lo pidió.
    assert visitor().refused("post", "auth/code/finish/", given, status=401) == "wrong_code"
    assert front.post("auth/code/finish/", given)["status"] == "authenticated"
    # Entró sin escribirla: lo sensible la pide igualmente.
    assert front.refused("delete", "me/second-factor/", status=403) == "confirmation_required"


def test_who_proves_an_address_for_the_first_time_sets_another_password(
    box: Mailbox, person: User
) -> None:
    """La cuenta pudo crearla otro con ese correo."""
    front = visitor()
    front.post("auth/code/", {"email": "eva@x.org"}, status=202)
    found = front.post("auth/code/finish/", {"code": code_in(box)})
    assert found["status"] == "new_password_required"
    assert front.refused("get", "me/", status=401) == "not_authenticated"

    body = {"token": found["password_token"], "password": NEW}
    capabilities.deactivate(CATALOG["recovery"], CLI)
    assert visitor().refused("post", "auth/password/", body, status=400) == "invalid_link"
    front.post("auth/password/", body)
    front.post("auth/login/", {"email": "eva@x.org", "password": NEW})


@pytest.mark.parametrize(
    ("path", "body"),
    [
        ("auth/signup/", {"email": "eva@x.org"}),
        ("auth/signup/finish/", {"token": "x", "password": NEW}),
        ("auth/recovery/", {"email": "eva@x.org"}),
        ("auth/code/", {"email": "eva@x.org"}),
        ("auth/code/finish/", {"code": "1234 5678"}),
        ("auth/passkey/options/", None),
        ("auth/passkey/", {"credential": {}}),
        ("auth/invitation/", {"token": "x"}),
        ("auth/invitation/signup/", {"token": "x", "password": NEW}),
    ],
)
def test_what_is_off_does_not_exist(front: Front, path: str, body: Any) -> None:
    assert front.refused("post", path, body, status=404) == "not_found"


# Passkeys


def test_a_passkey_from_its_creation_to_a_login(secure: Front, person: User) -> None:
    turn_on(PASSKEYS)
    device = Device(ORIGIN, "id.example.org")
    secure.post("auth/login/", EVA)
    options = json.dumps(secure.post("me/passkeys/options/")["options"])
    credential = json.loads(device.create(options))
    body = {"credential": credential, "name": "Portátil"}
    secure.post("me/passkeys/", body, status=204)
    # El reto ya se gastó.
    assert secure.refused("post", "me/passkeys/", body, status=403) == "invalid_passkey"
    (mine,) = secure.get("me/passkeys/")["results"]
    assert (mine["name"], mine["last_used_at"]) == ("Portátil", None)
    secure.post("auth/logout/")

    options = json.dumps(secure.post("auth/passkey/options/")["options"])
    answer = {"credential": json.loads(device.get(options))}
    assert secure.post("auth/passkey/", answer)["status"] == "authenticated"
    assert secure.get("me/")["email"] == "eva@x.org"
    secure.post("auth/logout/")
    # Lo que se grabó no se puede repetir.
    secure.post("auth/passkey/options/")
    assert secure.refused("post", "auth/passkey/", answer, status=401) == "invalid_passkey"

    secure.post("auth/login/", EVA)
    secure.delete(f"me/passkeys/{mine['id']}/")
    assert secure.get("me/passkeys/")["results"] == []


# Proveedores externos


def leave(front: Front, path: str, return_to: str = "/panel") -> dict[str, str]:
    """Lo que se le pide a Google, como lo pide un front."""
    url = front.post(path, {"return_to": return_to})["url"]
    assert url.startswith("https://accounts.google.com/o/oauth2/v2/auth?")
    return query(url)


def test_a_provider_comes_back_to_the_front(secure: Front, active: Google, person: User) -> None:
    link_to(person)
    assert secure.get("auth/")["providers"] == [{"code": "google", "name": "Google"}]
    # Otra página no lo puede empezar: hace falta el token.
    begin = "/api/v1/auth/providers/google/"
    started = secure.http.post(begin, {"return_to": "/"}, content_type="application/json")
    assert started.status_code == 403

    asked = leave(secure, "auth/providers/google/", "/panel?ver=todo")
    assert asked["redirect_uri"] == f"{ORIGIN}/login/with/google/callback/"
    assert come_back(secure.http, active, asked)["Location"] == "/panel?ver=todo"
    assert secure.get("auth/")["status"] == "authenticated"
    assert secure.get("me/")["email"] == "eva@x.org"
    # Ya hay alguien: no se cambia de persona sin salir.
    body = {"return_to": "/"}
    refused = secure.refused("post", "auth/providers/google/", body, status=409)
    assert refused == "already_authenticated"


def test_what_a_provider_could_not_do_is_said_on_the_way_back(
    secure: Front, active: Google, person: User
) -> None:
    begin = "auth/providers/google/"
    unknown = come_back(secure.http, active, leave(secure, begin, "/entrar?de=google#x"))
    assert unknown["Location"] == "/entrar?de=google&error=not_linked#x"
    active.status = 401
    failed = come_back(secure.http, active, leave(secure, begin))
    assert failed["Location"] == "/panel?error=rejected"
    active.status = 200
    asked = leave(secure, begin)
    callback = "/login/with/google/callback/"
    cancelled = secure.http.get(callback, {"state": asked["state"], "error": "access_denied"})
    assert cancelled["Location"] == "/panel?error=cancelled"
    assert secure.get("auth/")["status"] == "anonymous"
    # La vuelta que este navegador no empezó no lleva a ningún sitio que diga la dirección.
    assert come_back(visitor().http, active, asked).status_code == 400


@pytest.mark.parametrize(
    "path", ["https://malo.example/", "//malo.example/", "/\\malo.example/", "panel", ""]
)
def test_a_provider_only_comes_back_to_this_site(secure: Front, active: Google, path: str) -> None:
    body = {"return_to": path}
    assert secure.refused("post", "auth/providers/google/", body, status=400) == "invalid"


def test_the_second_factor_is_asked_after_a_provider_too(
    secure: Front, active: Google, person: User
) -> None:
    link_to(person)
    secure.post("auth/login/", EVA)
    secret = secure.post("me/second-factor/setup/")["secret"]
    secure.post("me/second-factor/enable/", {"code": code(secret)})
    secure.post("auth/logout/")
    forget_uses(person)

    asked = leave(secure, "auth/providers/google/")
    assert come_back(secure.http, active, asked)["Location"] == "/panel"
    assert secure.get("auth/")["status"] == "second_factor_required"
    done = secure.post("auth/second-factor/", {"code": code(secret)})
    assert done["status"] == "authenticated"


def test_linking_an_account_from_the_front(secure: Front, active: Google, person: User) -> None:
    secure.post("auth/login/", EVA)
    asked = leave(secure, "me/providers/google/", "/cuenta")
    assert come_back(secure.http, active, asked)["Location"] == "/cuenta"
    (linked,) = secure.get("me/providers/")["results"]
    assert (linked["code"], linked["linked"]) == ("google", True)
    again = come_back(secure.http, active, leave(secure, "me/providers/google/", "/cuenta"))
    assert again["Location"] == "/cuenta?error=already_linked"
    # Solo se vincula con la contraseña recién escrita.
    _later(secure, 11 * 60)
    body = {"return_to": "/cuenta"}
    refused = secure.refused("post", "me/providers/google/", body, status=403)
    assert refused == "confirmation_required"


def test_a_provider_that_is_off_does_not_exist(secure: Front) -> None:
    for code_ in ("google", "no-existe"):
        path, body = f"auth/providers/{code_}/", {"return_to": "/"}
        assert secure.refused("post", path, body, status=404) == "not_found"


def test_the_codes_on_the_way_back_are_those_of_the_api() -> None:
    for kind, found in views.CODES.items():
        assert CODES[kind][1] == found
    known = {*views.CODES.values(), *flow.FAILURES, views.EXPIRED, views.OFF}
    assert {name for name in known if f"`{name}`" not in RETURN} == set()


# Invitaciones


def test_an_invitation_with_and_without_an_account(
    secure: Front, owner: User, person: User
) -> None:
    turn_on(INVITATIONS)
    acme = Organization.objects.create(name="Acme", slug="acme")
    mine = {"token": invitations.invite(owner, acme, "eva@x.org").token}
    seen = secure.post("auth/invitation/", mine)
    assert (seen["organization"]["name"], seen["has_account"]) == ("Acme", True)
    assert secure.refused("post", "auth/invitation/accept/", mine, status=401)
    secure.post("auth/login/", EVA)
    # La de otra persona no la acepta esta cuenta.
    theirs = {"token": invitations.invite(owner, acme, "luis@x.org").token}
    assert secure.refused("post", "auth/invitation/accept/", theirs, status=403) == "other_account"
    assert secure.post("auth/invitation/accept/", mine)["slug"] == "acme"
    members = Membership.objects.in_organization(acme)
    assert members.get(user=person).status == Membership.Status.ACTIVE

    guest = visitor()
    assert guest.post("auth/invitation/", theirs)["has_account"] is False
    guest.post("auth/invitation/signup/", {**theirs, "password": NEW}, status=201)
    assert guest.refused("post", "auth/invitation/", theirs, status=400) == "invalid_link"
    guest.post("auth/login/", {"email": "luis@x.org", "password": NEW})
    assert [o["slug"] for o in guest.get("me/")["organizations"]] == ["acme"]
