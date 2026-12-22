"""El proveedor: código con PKCE, consentimiento, tokens y descubrimiento."""

import base64
import time
from collections.abc import Iterator
from concurrent.futures import ThreadPoolExecutor
from dataclasses import replace
from datetime import timedelta
from io import StringIO
from threading import Barrier
from typing import Any
from urllib.parse import parse_qs, urlencode, urlsplit

import pytest
from django.conf import settings as current
from django.core.checks import run_checks
from django.core.management import call_command
from django.core.management.base import CommandError
from django.db import connection
from django.test import Client as Http
from django.utils import timezone
from jwcrypto.common import JWException
from oauth2_provider.models import AccessToken, IDToken, RefreshToken
from oauth2_provider.settings import oauth2_settings
from pytest_django import Settings
from relying import CALLBACK, ISSUER, VERIFIER, App, challenge, claims_of, params_of

from accounts.models import User
from accounts.sessions import AUTHENTICATED_AT
from applications import services as applications
from applications.services import ClientKind
from audit.models import AuditEvent
from core import signing
from core.models import SigningKey
from installation import maintenance
from oidc.models import AuthorizationCode, Consent
from organizations.models import Membership, Organization

pytestmark = pytest.mark.django_db
PASSWORD = "caballo grapa correcto bateria"


@pytest.fixture(autouse=True)
def issuer(owner: User, settings: Settings) -> Iterator[None]:
    settings.KRONIAM = replace(settings.KRONIAM, public_url=ISSUER)
    oauth2_settings.reload()
    yield
    oauth2_settings.reload()


@pytest.fixture
def member(person: User) -> User:
    Membership.objects.create(
        user=person,
        organization=Organization.objects.get(is_default=True),
        status=Membership.Status.ACTIVE,
    )
    return person


@pytest.fixture
def app(owner: User, member: User) -> App:
    return App.create(owner, member)


def age_session(app: App, seconds: int) -> None:
    """Como si la persona hubiera escrito la contraseña hace ``seconds``."""
    session = app.browser.session
    session[AUTHENTICATED_AT] = int(time.time()) - seconds
    session.save()


# Descubrimiento


def test_the_security_checks_have_nothing_to_say() -> None:
    found = run_checks(include_deployment_checks=True)
    assert [m for m in found if str(m.id).startswith("oauth2_provider")] == []
    gates = {k for k in oauth2_settings.defaults if k.startswith("COMPLIANT_BCP_RFC9700")}
    assert len(gates) == 10
    assert all(current.OAUTH2_PROVIDER[gate] is True for gate in gates)


def test_discovery_publishes_only_what_works() -> None:
    data, oauth = (
        Http().get(f"/.well-known/{name}").json()
        for name in ("openid-configuration", "oauth-authorization-server")
    )
    assert oauth == data
    assert data["issuer"] == ISSUER
    addresses = [v for k, v in data.items() if k.endswith(("_endpoint", "_uri"))]
    assert len(addresses) == 7
    for address in addresses:
        assert address.startswith(f"{ISSUER}/oauth/")
        assert Http().get(address.removeprefix(ISSUER)).status_code != 404
    assert data["grant_types_supported"] == [
        *("authorization_code", "refresh_token", "client_credentials"),
    ]
    assert data["response_types_supported"] == ["code"]
    assert data["code_challenge_methods_supported"] == ["S256"]
    assert data["id_token_signing_alg_values_supported"] == ["RS256"]


def test_without_a_public_url_there_is_no_provider(settings: Settings) -> None:
    settings.KRONIAM = replace(settings.KRONIAM, public_url=None)
    for path in (".well-known/openid-configuration", "oauth/jwks.json", "oauth/authorize"):
        assert Http().get(f"/{path}").status_code == 404
    assert Http().post("/oauth/token").status_code == 404


def test_jwks_has_only_public_keys() -> None:
    response = Http().get("/oauth/jwks.json")
    (key,) = response.json()["keys"]
    assert set(key) == {"kty", "n", "e", "kid", "use", "alg"}
    assert (key["alg"], len(base64.urlsafe_b64decode(key["n"] + "==")) * 8) == ("RS256", 3072)
    assert response["Cache-Control"] == "public, max-age=3600"
    # En la base está cifrada.
    assert SigningKey.objects.get().private_key.startswith("v1.")


# Autorización


def test_the_whole_flow(app: App) -> None:
    page = app.ask(scope="openid email profile")
    assert page.status_code == 200
    text = page.content.decode()
    for part in ("Notas", "Ver tu correo", "Ver tu nombre", app.user.email, "app.example.org"):
        assert part in text
    answer = params_of(app.decide(scope="openid email profile"))
    assert (answer["state"], answer["iss"]) == ("s1", ISSUER)

    response = app.token(answer["code"])
    assert response["Content-Type"] == "application/json"
    assert response["Cache-Control"] == "no-store"
    data = response.json()
    assert (data["token_type"], data["expires_in"]) == ("Bearer", 600)
    assert data["refresh_token"]

    header, claims = claims_of(data["id_token"])
    assert (header["alg"], header["kid"]) == ("RS256", SigningKey.objects.get().kid)
    assert (claims["iss"], claims["aud"]) == (ISSUER, app.client.client_id)
    assert (claims["sub"], claims["nonce"]) == (str(app.user.pk), "n1")
    assert claims["exp"] - claims["iat"] == pytest.approx(300, abs=2)
    assert claims["email"] == app.user.email
    organization = str(app.client.application.organization_id)
    assert claims["organization"] == organization

    assert app.userinfo(data["access_token"]).json() == {
        "sub": str(app.user.pk),
        "email": app.user.email,
        "name": app.user.display_name,
        "organization": organization,
    }
    entered = AuditEvent.objects.get(action="application.entered")
    assert entered.actor_id == app.user.pk
    assert entered.metadata == {"client_id": app.client.client_id, "organization": organization}


def test_a_verified_email_is_told_with_its_scope(app: App) -> None:
    User.objects.filter(pk=app.user.pk).update(email_verified_at=timezone.now())

    told = claims_of(app.tokens(scope="openid email")["id_token"])[1]
    assert told["email_verified"] is True
    assert "email_verified" not in claims_of(app.tokens()["id_token"])[1]


def test_only_the_scopes_accepted_are_told(app: App) -> None:
    data = app.tokens()
    assert "email" not in claims_of(data["id_token"])[1]
    assert set(app.userinfo(data["access_token"]).json()) == {"sub", "organization"}


def test_nothing_usable_is_stored(app: App) -> None:
    code = app.code()
    row = AuthorizationCode.objects.get()
    assert code not in str(vars(row))
    # Quien lea la base no puede canjear lo que ve.
    assert app.token(row.code).json()["error"] == "invalid_grant"
    token = app.token(code).json()["access_token"]
    with connection.cursor() as cursor:
        cursor.execute("SELECT * FROM oauth2_provider_accesstoken")
        assert token not in str(cursor.fetchall())


@pytest.mark.parametrize(
    ("changes", "error"),
    [
        ({"code_challenge_method": "plain"}, "invalid_request"),
        ({"code_challenge_method": None}, "invalid_request"),
        ({"code_challenge": None, "code_challenge_method": None}, "invalid_request"),
        ({"code_challenge": "x" * 42}, "invalid_request"),
        ({"code_challenge": "x" * 200}, "invalid_request"),
        ({"code_challenge": "x" * 42 + "\0"}, "invalid_request"),
        ({"nonce": "x" * 256}, "invalid_request"),
        ({"nonce": "a\0b"}, "invalid_request"),
        ({"response_type": "token"}, "unsupported_response_type"),
        ({"response_type": "id_token"}, "unsupported_response_type"),
        ({"response_type": "code token"}, "unauthorized_client"),
        ({"response_type": "code id_token"}, "unauthorized_client"),
        ({"response_type": None}, "invalid_request"),
        ({"scope": "openid admin"}, "invalid_scope"),
        ({"resource": "https://api.example.org"}, "invalid_target"),
        ({"request": "x.y.z"}, "request_not_supported"),
        ({"request_uri": "https://evil.example/r"}, "request_uri_not_supported"),
        ({"response_mode": "fragment"}, "invalid_request"),
        ({"prompt": "create"}, "invalid_request"),
        ({"prompt": "none login"}, "invalid_request"),
        ({"max_age": "-1"}, "invalid_request"),
    ],
)
def test_what_is_not_offered_is_rejected(
    app: App, changes: dict[str, str | None], error: str
) -> None:
    for response in (app.ask(**changes), app.decide("allow", **changes)):
        answer = params_of(response)
        assert (answer["error"], answer["state"], answer["iss"]) == (error, "s1", ISSUER)
    assert not AuthorizationCode.objects.exists()


@pytest.mark.parametrize(
    "uri",
    [
        None,
        CALLBACK + "/",
        CALLBACK + "?x=1",
        CALLBACK + "#x",
        CALLBACK.upper(),
        CALLBACK.replace("https", "http"),
        "https://app.example.org:443/callback",
        "https://app.example.org/a/../callback",
        "https://evil.example/callback",
        "https://app.example.org@evil.example/callback",
    ],
)
def test_the_redirect_has_to_be_exact(app: App, uri: str | None) -> None:
    for response in (app.ask(redirect_uri=uri), app.decide(redirect_uri=uri)):
        assert response.status_code == 400
        assert "No se puede continuar" in response.content.decode()


@pytest.mark.parametrize("client_id", [None, "x", "\x00", "https://evil.example/client.json"])
def test_an_unknown_client_goes_nowhere(app: App, client_id: str | None) -> None:
    assert app.ask(client_id=client_id).status_code == 400
    # Se comprueba antes de pedir la contraseña.
    assert Http().get("/oauth/authorize", app.query(client_id=client_id)).status_code == 400


def test_a_repeated_parameter_is_rejected(app: App) -> None:
    query = app.query() | {"redirect_uri": [CALLBACK, "https://evil.example/"]}
    assert app.browser.get("/oauth/authorize", query).status_code == 400


def test_a_malformed_claims_parameter_is_not_a_failure(app: App) -> None:
    assert app.ask(claims="{").status_code == 400


def test_the_form_needs_its_csrf_token(app: App) -> None:
    browser = Http(enforce_csrf_checks=True)
    browser.force_login(app.user)
    sent = browser.post("/oauth/authorize", {"decision": "allow"}, query_params=app.query())
    assert sent.status_code == 403


def test_a_request_sent_by_post_continues_as_get(app: App) -> None:
    """OpenID Connect admite la petición en el cuerpo; pasa a la dirección sin cambiar nada."""
    browser = Http(enforce_csrf_checks=True)
    browser.force_login(app.user)
    sent = browser.post("/oauth/authorize", app.query())
    assert sent.status_code == 303
    location = urlsplit(sent["Location"])
    assert location.path == "/oauth/authorize"
    assert {key: values[0] for key, values in parse_qs(location.query).items()} == app.query()
    assert browser.get(sent["Location"]).templates[0].name == "oidc/consent.html"
    # Con la petición en la dirección es el formulario de permiso, y necesita su token.
    decided = browser.post("/oauth/authorize", app.query(), query_params=app.query())
    assert decided.status_code == 403


def test_cancelling_tells_the_application(app: App) -> None:
    answer = params_of(app.decide("deny"))
    assert (answer["error"], answer["state"], answer["iss"]) == ("access_denied", "s1", ISSUER)
    assert not Consent.objects.exists()


# Consentimiento


def test_the_permission_is_asked_once(app: App) -> None:
    app.code()
    assert "code" in params_of(app.ask())
    # Más de lo aceptado se vuelve a pedir, y se suma.
    assert app.ask(scope="openid email").status_code == 200
    app.code(scope="openid email")
    assert Consent.objects.get().scopes == {"openid", "email"}
    for prompt in ("consent", "select_account"):
        assert app.ask(prompt=prompt).status_code == 200


def test_revoking_the_permission_ends_what_was_issued(app: App, owner: User) -> None:
    data, pending = app.tokens(), app.code()
    consent = Consent.objects.get()
    address = f"/account/applications/{consent.pk}/revoke/"
    assert "Notas" in app.browser.get("/account/").content.decode()

    stranger = Http()
    stranger.force_login(owner)
    stranger.post(address)
    assert Consent.objects.exists()

    app.browser.post(address)
    assert app.userinfo(data["access_token"]).status_code == 401
    assert app.token(pending).json()["error"] == "invalid_grant"
    assert app.ask().status_code == 200
    assert AuditEvent.objects.filter(action="consent.revoked").count() == 1


def test_silent_requests_never_show_a_page(app: App) -> None:
    anonymous = params_of(Http().get("/oauth/authorize", app.query(prompt="none")))
    assert (anonymous["error"], anonymous["iss"]) == ("login_required", ISSUER)
    assert params_of(app.ask(prompt="none"))["error"] == "consent_required"
    app.code()
    assert "code" in params_of(app.ask(prompt="none"))
    age_session(app, 100)
    assert params_of(app.ask(prompt="none", max_age="60"))["error"] == "login_required"


# Persona


def test_who_has_not_logged_in_does_it_first(app: App) -> None:
    browser = Http()
    asked = browser.get("/oauth/authorize", app.query(prompt="login consent", max_age="0"))
    assert asked["Location"].startswith("/login/?next=/oauth/authorize")
    page = browser.get(asked["Location"])
    data = {"email": app.user.email, "password": PASSWORD, "next": page.context["next"]}
    entered = browser.post("/login/", data)
    # Una página y no una redirección: Chrome cortaría la cadena al salir del sitio.
    assert entered.status_code == 200
    target = entered.context["url"]
    assert "prompt=consent" in target
    assert "max_age" not in target
    assert "Permitir" in browser.get(target).content.decode()


@pytest.mark.parametrize("changes", [{"prompt": "login"}, {"max_age": "60"}, {"max_age": "0"}])
def test_the_application_can_ask_for_the_password_again(app: App, changes: dict[str, str]) -> None:
    app.code()
    age_session(app, 3600)
    query = app.query(**changes)
    page = app.browser.get("/oauth/authorize", query)
    assert "Confirma que eres tú" in page.content.decode()

    def write(password: str) -> Any:
        data = {"confirm_password": password, "confirm_method": "GET"}
        return app.browser.post("/oauth/authorize", data, query_params=query)

    assert "Confirma que eres tú" in write("no es").content.decode()
    code = params_of(app.browser.get(write(PASSWORD).context["url"]))["code"]
    claims = claims_of(app.token(code).json()["id_token"])[1]
    assert claims["auth_time"] == pytest.approx(time.time(), abs=20)


def test_auth_time_is_that_of_this_session(app: App) -> None:
    age_session(app, 3600)
    # Entrar en otro navegador no rejuvenece esta sesión.
    Http().force_login(app.user)
    claims = claims_of(app.tokens()["id_token"])[1]
    assert claims["auth_time"] == pytest.approx(time.time() - 3600, abs=20)


def test_only_members_of_an_organization_that_uses_it_enter(app: App, owner: User) -> None:
    data, pending = app.tokens(), app.code()
    home = Organization.objects.get()
    applications.withdraw(owner, app.client.application, home)
    assert params_of(app.ask())["error"] == "access_denied"
    assert app.token(pending).json()["error"] == "invalid_grant"
    assert app.userinfo(data["access_token"]).status_code == 401
    applications.give(owner, app.client.application, home)
    assert app.userinfo(data["access_token"]).status_code == 200


def test_a_suspended_user_loses_everything_at_once(app: App) -> None:
    data, pending = app.tokens(), app.code()
    User.objects.filter(pk=app.user.pk).update(status=User.Status.SUSPENDED)
    assert app.token(pending).json()["error"] == "invalid_grant"
    assert app.userinfo(data["access_token"]).status_code == 401
    assert app.ask()["Location"].startswith("/login/")


def test_a_disabled_application_stops_at_once(app: App, owner: User) -> None:
    data, pending = app.tokens(), app.code()
    applications.set_active(owner, app.client.application, False)
    assert app.ask().status_code == 400
    assert app.token(pending).json()["error"] == "invalid_client"
    assert app.userinfo(data["access_token"]).status_code == 401


# Canje


def test_the_code_works_once(app: App) -> None:
    code = app.code()
    assert app.token(code).status_code == 200
    assert app.token(code).json()["error"] == "invalid_grant"
    # Repetirlo revoca lo que emitió: alguien más lo tiene (RFC 6749, 4.1.2).
    assert not AccessToken.objects.exists()


def test_the_code_expires(app: App) -> None:
    code = app.code()
    left = AuthorizationCode.objects.get().expires - timezone.now()
    assert timedelta(seconds=30) < left <= timedelta(seconds=60)
    AuthorizationCode.objects.update(expires=timezone.now())
    assert app.token(code).json()["error"] == "invalid_grant"


@pytest.mark.parametrize(
    ("changes", "error"),
    [
        ({"code_verifier": "x" * 64}, "invalid_grant"),
        ({"code_verifier": challenge()}, "invalid_grant"),
        ({"code_verifier": None}, "invalid_request"),
        ({"redirect_uri": CALLBACK + "/"}, "invalid_request"),
        ({"redirect_uri": None}, "invalid_request"),
        ({"client_secret": "x"}, "invalid_client"),
        ({"client_secret": None}, "invalid_client"),
        ({"client_secret": ""}, "invalid_client"),
        ({"code": "x"}, "invalid_grant"),
        ({"code": "\0"}, "invalid_grant"),
        ({"client_id": "\0"}, "invalid_client"),
        ({"code_verifier": "\0" * 43}, "invalid_grant"),
        ({"resource": "https://api.example.org"}, "invalid_target"),
        ({"grant_type": "password", "username": "a", "password": "b"}, "unsupported_grant_type"),
        ({"grant_type": "client_credentials"}, "unauthorized_client"),  # solo para una API (T5-08)
        ({"grant_type": "refresh_token", "refresh_token": "x"}, "invalid_grant"),
        ({"grant_type": "implicit"}, "unsupported_grant_type"),
        (
            {"grant_type": "urn:ietf:params:oauth:grant-type:device_code"},
            "unsupported_grant_type",
        ),
        ({"grant_type": None}, "unsupported_grant_type"),
    ],
)
def test_a_wrong_exchange_gives_nothing(
    app: App, changes: dict[str, str | None], error: str
) -> None:
    code = changes.get("code") or app.code()
    rest = {name: value for name, value in changes.items() if name != "code"}
    response = app.token(code, **rest)
    assert response.json()["error"] == error
    assert response.status_code == (401 if error == "invalid_client" else 400)
    assert response["Content-Type"] == "application/json"
    assert response["Cache-Control"] == "no-store"
    assert not AccessToken.objects.exists()


def test_a_code_belongs_to_its_client(app: App, owner: User) -> None:
    other = App.create(owner, app.user, code="otra")
    assert other.token(app.code()).json()["error"] == "invalid_grant"


def test_a_client_can_identify_itself_with_basic(app: App) -> None:
    basic = base64.b64encode(f"{app.client.client_id}:{app.secret}".encode()).decode()
    data = {
        "grant_type": "authorization_code",
        "code": app.code(),
        "redirect_uri": CALLBACK,
        "code_verifier": VERIFIER,
    }
    response = Http().post("/oauth/token", data, headers={"Authorization": f"Basic {basic}"})
    assert response.status_code == 200


def test_a_frontend_depends_on_its_verifier(owner: User, member: User) -> None:
    app = App.create(owner, member, kind=ClientKind.FRONTEND)
    assert app.secret == ""
    assert app.token(app.code(), code_verifier="x" * 64).json()["error"] == "invalid_grant"
    assert app.tokens()["id_token"]


def test_userinfo_wants_an_access_token_in_the_header(app: App) -> None:
    data = app.tokens()
    in_address = Http().get("/oauth/userinfo", {"access_token": data["access_token"]})
    assert in_address.status_code == 400
    assert Http().get("/oauth/userinfo").status_code == 401
    refused = app.userinfo("x")
    assert refused.status_code == 401
    assert app.userinfo("a%00b").status_code == 401
    assert "invalid_token" in refused["WWW-Authenticate"]
    # Un ID Token dice quién es, no da acceso.
    assert app.userinfo(data["id_token"]).status_code == 401


# Claves de firma


def keys(*arguments: str) -> str:
    output = StringIO()
    call_command("keys", *arguments, stdout=output)
    return output.getvalue()


def published() -> list[str]:
    return [key["kid"] for key in Http().get("/oauth/jwks.json").json()["keys"]]


def travel(patch: pytest.MonkeyPatch, by: timedelta) -> None:
    now = timezone.now() + by
    patch.setattr("django.utils.timezone.now", lambda: now)


def test_rotating_keeps_the_current_id_tokens(app: App, monkeypatch: pytest.MonkeyPatch) -> None:
    before = app.tokens()["id_token"]
    old = claims_of(before)[0]["kid"]
    new = keys("rotate").split()[0]
    # Publicada, pero todavía no firma: nadie recibe una firma que no pueda comprobar.
    assert published() == [old, new]
    assert claims_of(app.tokens()["id_token"])[0]["kid"] == old
    assert "siguiente" in keys("list")
    with pytest.raises(CommandError, match="Ya hay una clave"):
        keys("rotate")

    with monkeypatch.context() as patch:
        travel(patch, signing.LEAD - timedelta(minutes=1))
        assert signing.active().thumbprint() == old
    with monkeypatch.context() as patch:
        travel(patch, signing.LEAD)
        assert signing.active().thumbprint() == new
        assert published() == [old, new]
        assert claims_of(before)[1]["sub"] == str(app.user.pk)
        assert "retirándose" in keys("list")
    with monkeypatch.context() as patch:
        travel(patch, signing.LEAD + signing.RETAIN)
        assert published() == [new]
        keys("rotate")
        assert not SigningKey.objects.filter(kid=old).exists()
    # Se conserva más de lo que dura lo firmado, y se publica antes de lo que dura una caché.
    lifetime = timedelta(seconds=current.OAUTH2_PROVIDER["ID_TOKEN_EXPIRE_SECONDS"])
    assert lifetime < signing.RETAIN
    assert signing.MAX_AGE < signing.LEAD


def test_a_leaked_key_is_withdrawn_at_once(app: App) -> None:
    before = app.tokens()["id_token"]
    keys("rotate")
    new = keys("rotate", "--compromised").split()[0]
    assert published() == [new]
    with pytest.raises(JWException):
        claims_of(before)
    assert claims_of(app.tokens()["id_token"])[0]["kid"] == new
    events = AuditEvent.objects.filter(action="signing_key.rotated").order_by("id")
    assert [event.metadata["compromised"] for event in events] == [False, True]


# Mantenimiento


def test_maintenance_forgets_expired_tokens(app: App) -> None:
    app.tokens()
    app.code()
    assert maintenance.run().issued == 0
    models: tuple[Any, ...] = (AuthorizationCode, AccessToken, IDToken)
    for model in models:
        model.objects.update(expires=timezone.now())
    # Los dos códigos se van; la renovación sigue valiendo y conserva lo que acompaña.
    assert maintenance.run().issued == 2
    assert AccessToken.objects.exists()
    lifetime = timedelta(seconds=oauth2_settings.REFRESH_TOKEN_EXPIRE_SECONDS)
    AccessToken.objects.update(expires=timezone.now() - lifetime)
    assert maintenance.run().issued == 3
    assert not any(model.objects.exists() for model in (*models, RefreshToken))


def test_maintenance_keeps_a_revoked_refresh_token_while_it_could_return(app: App) -> None:
    first = app.tokens()["refresh_token"]
    assert app.refresh(first).status_code == 200
    maintenance.run()
    # Si vuelve, se reconoce y se revoca la familia.
    assert RefreshToken.objects.filter(revoked__isnull=False).exists()
    lifetime = timedelta(seconds=oauth2_settings.REFRESH_TOKEN_EXPIRE_SECONDS)
    RefreshToken.objects.update(revoked=timezone.now() - lifetime)
    maintenance.run()
    assert not RefreshToken.objects.exists()


def test_the_theme_button_also_leaves_with_a_page(app: App) -> None:
    app.code()
    target = f"/oauth/authorize?{urlencode(app.query())}"
    assert app.browser.post("/theme/", {"next": target}).context["url"] == target
    assert app.browser.post("/theme/", {"next": "/account/"}).status_code == 302


def test_the_page_that_leaves_goes_on_once_through_a_lowercase_step(app: App) -> None:
    """La recarga pasa por una clave en minúsculas: hay navegadores que la convierten."""
    app.code()
    target = f"/oauth/authorize?{urlencode(app.query())}"
    page = app.browser.post("/theme/", {"next": target})
    step = page.context["step"]
    assert step == step.lower()
    assert f'content="0;url={step}"' in page.content.decode()
    assert app.browser.get(step.upper().replace("/LEAVE/", "/leave/"))["Location"] == target
    # Una sola vez; una clave desconocida lleva al inicio.
    assert app.browser.get(step)["Location"] == "/"


# A la vez


@pytest.mark.django_db(transaction=True)
def test_two_exchanges_at_once_give_one_token(app: App) -> None:
    code, workers = app.code(), 4
    barrier = Barrier(workers)

    def exchange(_: int) -> int:
        barrier.wait()
        try:
            return int(app.token(code).status_code)
        finally:
            connection.close()

    with ThreadPoolExecutor(workers) as pool:
        answers = sorted(pool.map(exchange, range(workers)))
    assert answers == [200, 400, 400, 400]
    # Los que llegan tarde lo encuentran usado y revocan lo emitido.
    assert not AccessToken.objects.exists()
