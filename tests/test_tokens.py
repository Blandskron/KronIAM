"""Ciclo de los tokens: roles de aplicación, audiencia, renovación, introspección y salida."""

import time
from collections.abc import Iterator
from concurrent.futures import ThreadPoolExecutor
from dataclasses import replace
from datetime import timedelta
from statistics import median
from threading import Barrier
from typing import Any

import pytest
from conftest import PASSWORD
from django.core.exceptions import PermissionDenied, ValidationError
from django.db import connection
from django.test import Client as Http
from django.utils import timezone
from oauth2_provider.models import AccessToken, RefreshToken
from oauth2_provider.settings import oauth2_settings
from pytest_django import Settings
from relying import GOODBYE, ISSUER, App, claims_of, params_of

from accounts.models import User
from applications import roles
from applications import services as applications
from applications.models import ApplicationRole
from applications.services import ClientKind
from audit.models import AuditEvent
from authorization import people
from authorization.people import AlreadyAssignedError, NotMemberError
from core import signing
from oidc import services as oidc
from oidc.models import Consent
from organizations.models import Membership, Organization

pytestmark = pytest.mark.django_db
API = "https://api.notas.example.org"
OTHER_API = "https://api.tareas.example.org"
NEW = "otra frase larga y distinta"


@pytest.fixture(autouse=True)
def issuer(owner: User, settings: Settings) -> Iterator[None]:
    settings.KRONIAM = replace(settings.KRONIAM, public_url=ISSUER)
    oauth2_settings.reload()
    yield
    oauth2_settings.reload()


@pytest.fixture
def home() -> Organization:
    return Organization.objects.get(is_default=True)


@pytest.fixture
def member(person: User, home: Organization) -> User:
    Membership.objects.create(user=person, organization=home, status=Membership.Status.ACTIVE)
    return person


@pytest.fixture
def app(owner: User, member: User) -> App:
    return App.create(owner, member, resource=API)


@pytest.fixture
def editor(owner: User, app: App) -> ApplicationRole:
    return roles.define(owner, app.client.application, "editor", "Editor")


def other_organization(owner: User, slug: str = "otra") -> Organization:
    organization = Organization.objects.create(name=slug.title(), slug=slug)
    Membership.objects.create(user=owner, organization=organization, status="active")
    return organization


# Roles de aplicación


def test_a_role_is_granted_per_organization(
    owner: User, member: User, home: Organization, app: App, editor: ApplicationRole
) -> None:
    application = app.client.application
    assert roles.codes(member, application, home) == []
    roles.grant(owner, editor, member, home)
    assert roles.codes(member, application, home) == ["editor"]
    with pytest.raises(AlreadyAssignedError):
        roles.grant(owner, editor, member, home)
    # En otra organización que también la usa, no tiene ninguno.
    other = other_organization(owner)
    applications.give(owner, application, other)
    Membership.objects.create(user=member, organization=other, status="active")
    assert roles.codes(member, application, other) == []
    granted = AuditEvent.objects.get(action="application_role.granted")
    assert (granted.subject_id, granted.metadata) == (member.pk, {"role": "editor"})


def test_a_role_needs_an_organization_that_uses_it_and_a_member(
    owner: User, person: User, home: Organization, app: App, editor: ApplicationRole
) -> None:
    other = other_organization(owner)
    with pytest.raises(roles.NotUsedError):
        roles.grant(owner, editor, owner, other)
    with pytest.raises(NotMemberError):
        roles.grant(owner, editor, User.objects.create_user("x@x.org"), home)
    with pytest.raises(ValidationError):
        roles.grant(owner, editor, person, home, timezone.now())


def test_whoever_administers_cannot_grant_without_assigning_roles(
    owner: User, member: User, home: Organization, app: App, editor: ApplicationRole
) -> None:
    admin = User.objects.create_user("admin@x.org", status=User.Status.ACTIVE)
    Membership.objects.create(user=admin, organization=home, status="active")
    people.assign_role(owner, admin, "org.admin", home)
    # Puede definir roles de las aplicaciones que administra, pero no concederlos.
    assert roles.define(admin, app.client.application, "lector", "Lector")
    with pytest.raises(PermissionDenied):
        roles.grant(admin, editor, member, home)
    with pytest.raises(PermissionDenied):
        roles.grant(member, editor, member, home)
    # Ni defina roles de una aplicación ajena.
    with pytest.raises(PermissionDenied):
        roles.define(member, app.client.application, "jefe", "Jefe")


def test_a_role_expires_and_can_be_granted_again(
    owner: User, member: User, home: Organization, app: App, editor: ApplicationRole
) -> None:
    application = app.client.application
    soon = timezone.now() + timedelta(minutes=1)
    assignment = roles.grant(owner, editor, member, home, soon)
    type(assignment).objects.in_organization(home).update(expires_at=timezone.now())
    assert roles.codes(member, application, home) == []
    assignment = roles.grant(owner, editor, member, home)
    roles.revoke(owner, assignment)
    assert roles.codes(member, application, home) == []


def test_roles_vanish_when_the_access_does(
    owner: User, member: User, home: Organization, app: App, editor: ApplicationRole
) -> None:
    application = app.client.application
    roles.grant(owner, editor, member, home)
    applications.set_active(owner, application, False)
    assert roles.codes(member, application, home) == []
    applications.set_active(owner, application, True)
    Membership.objects.in_organization(home).filter(user=member).update(status="suspended")
    assert roles.codes(member, application, home) == []


def test_the_role_code_is_validated(owner: User, app: App, editor: ApplicationRole) -> None:
    for code in ("Editor", "1x", "a b", "", "editor"):
        with pytest.raises(ValidationError):
            roles.define(owner, app.client.application, code, "X")


# Audiencia y claims


def test_a_token_for_the_api_of_its_application(
    owner: User, home: Organization, app: App, editor: ApplicationRole
) -> None:
    roles.grant(owner, editor, app.user, home)
    data = app.tokens(resource=API)
    seen = app.introspect(data["access_token"]).json()
    assert seen == {
        "active": True,
        "iss": ISSUER,
        "sub": str(app.user.pk),
        "aud": [API],
        "subject_type": "person",
        "client_id": app.client.client_id,
        "scope": "openid",
        "iat": seen["exp"] - 600,
        "exp": seen["exp"],
        "organization": str(home.pk),
        "roles": ["editor"],
        "permissions": [],
        "auth_time": seen["auth_time"],
        "acr": "1",
    }
    assert seen["exp"] == pytest.approx(time.time() + 600, abs=5)
    assert seen["auth_time"] == claims_of(data["id_token"])[1]["auth_time"]
    # Sirve también para pedir sus datos.
    assert app.userinfo(data["access_token"]).status_code == 200


def test_a_token_without_audience_is_not_for_any_api(app: App) -> None:
    data = app.tokens()
    assert app.introspect(data["access_token"]).json() == {"active": False}
    assert app.userinfo(data["access_token"]).status_code == 200


@pytest.mark.parametrize("resource", [OTHER_API, API + "/", f"{API}/notas"])
def test_only_the_resource_of_its_application(owner: User, app: App, resource: str) -> None:
    App.create(owner, app.user, code="tareas", resource=OTHER_API)
    answer = params_of(app.ask(resource=resource))
    assert (answer["error"], answer["state"]) == ("invalid_target", "s1")
    code = app.code()
    assert app.token(code, resource=resource).json()["error"] == "invalid_target"


def test_a_token_of_one_application_is_rejected_by_another(owner: User, app: App) -> None:
    other = App.create(owner, app.user, code="tareas", resource=OTHER_API)
    token = app.tokens(resource=API)["access_token"]
    assert other.introspect(token).json() == {"active": False}
    assert app.introspect(other.tokens(resource=OTHER_API)["access_token"]).json() == {
        "active": False
    }


def test_the_roles_go_in_the_id_token_only_if_asked(
    owner: User, home: Organization, app: App, editor: ApplicationRole
) -> None:
    roles.grant(owner, editor, app.user, home)
    other = App.create(owner, app.user, code="tareas")
    manager = roles.define(owner, other.client.application, "jefe", "Jefe")
    roles.grant(owner, manager, app.user, home)
    assert "roles" not in claims_of(app.tokens()["id_token"])[1]
    page = app.ask(scope="openid roles", prompt="consent")
    assert "Saber tus roles en ella" in page.content.decode()
    data = app.tokens(scope="openid roles")
    # Solo los de la aplicación que lo pide.
    assert claims_of(data["id_token"])[1]["roles"] == ["editor"]
    assert app.userinfo(data["access_token"]).json()["roles"] == ["editor"]


# Introspección


def test_only_a_confidential_client_of_the_audience_asks(owner: User, app: App) -> None:
    token = app.tokens(resource=API)["access_token"]
    for credentials in ({}, {"client_id": app.client.client_id, "client_secret": "x"}):
        answer = Http().post("/oauth/introspect", {"token": token, **credentials})
        assert (answer.status_code, answer.json()) == (401, {"error": "invalid_client"})
    frontend = App.create(owner, app.user, code="tareas", kind=ClientKind.FRONTEND)
    assert frontend.introspect(token).status_code == 401
    # Un cliente sin API, aunque sea de la misma persona, tampoco ve nada.
    no_api = App.create(owner, app.user, code="otra")
    assert no_api.introspect(token).json() == {"active": False}
    applications.set_client_enabled(owner, app.client, False)
    assert app.introspect(token).status_code == 401


@pytest.mark.parametrize("value", ["", "x", "a\0b", "Bearer x"])
def test_an_unknown_token_is_inactive(app: App, value: str) -> None:
    assert app.introspect(value).json() == {"active": False}


def test_a_suspended_user_is_inactive_at_once_and_stays_so(owner: User, app: App) -> None:
    data = app.tokens(resource=API)
    people.suspend(owner, app.user)
    assert app.introspect(data["access_token"]).json() == {"active": False}
    assert app.refresh(data["refresh_token"]).json()["error"] == "invalid_grant"
    # Reactivarlo no devuelve lo emitido.
    people.reactivate(owner, app.user)
    assert app.introspect(data["access_token"]).json() == {"active": False}
    assert app.refresh(data["refresh_token"]).json()["error"] == "invalid_grant"


def test_changing_the_password_withdraws_what_was_given(app: App) -> None:
    """Quien la cambia por si se la robaron corta también lo que se consiguió con ella."""
    data = app.tokens(resource=API)
    browser = Http()
    browser.post("/login/", {"email": app.user.email, "password": PASSWORD})
    form = {"current": PASSWORD, "password": NEW, "password_again": NEW}

    assert browser.post("/account/password/", form).status_code == 302

    assert app.introspect(data["access_token"]).json() == {"active": False}
    assert app.refresh(data["refresh_token"]).json()["error"] == "invalid_grant"
    # El permiso sigue: al volver a entrar no se lo piden otra vez.
    assert Consent.objects.filter(user=app.user).exists()


def test_the_introspection_reads_little(
    app: App, django_assert_max_num_queries: Any, capsys: pytest.CaptureFixture[str]
) -> None:
    """Lo que cuesta cada consulta. ``-s`` escribe la mediana."""
    token = app.tokens(resource=API)["access_token"]
    caller = app.client
    with django_assert_max_num_queries(6):
        assert oidc.introspect(token, caller)["active"]
    # Un solo cliente: cada uno nuevo vuelve a cargar el middleware.
    http, data = Http(), {"token": token, **app.credentials()}
    times = []
    for _ in range(50):
        start = time.perf_counter()
        http.post("/oauth/introspect", data)
        times.append(time.perf_counter() - start)
    with capsys.disabled():
        print(f"\nintrospección, {connection.vendor}: {median(times) * 1000:.1f} ms")


# Renovación


def test_refreshing_rotates_and_keeps_the_audience(app: App) -> None:
    first = app.tokens(resource=API)
    assert first["refresh_token"]
    second = app.refresh(first["refresh_token"]).json()
    assert {"access_token", "refresh_token", "expires_in"} <= set(second)
    assert "id_token" not in second
    assert second["refresh_token"] != first["refresh_token"]
    assert app.introspect(second["access_token"]).json()["aud"] == [API]
    assert app.introspect(first["access_token"]).json() == {"active": False}
    widened = app.refresh(second["refresh_token"], scope="openid email")
    assert widened.json()["error"] == "invalid_scope"


def test_reusing_a_refresh_token_revokes_its_family(app: App) -> None:
    first = app.tokens(resource=API)
    second = app.refresh(first["refresh_token"]).json()
    assert app.refresh(first["refresh_token"]).json()["error"] == "invalid_grant"
    assert app.introspect(second["access_token"]).json() == {"active": False}
    assert app.refresh(second["refresh_token"]).json()["error"] == "invalid_grant"


def replays() -> list[tuple[Any, ...]]:
    rows = AuditEvent.objects.filter(action="token.replayed").order_by("created_at")
    return [(e.outcome, e.actor_type, e.subject_id, e.metadata["kind"]) for e in rows]


def test_a_replay_is_audited_once(app: App) -> None:
    """Es la señal de un robo. Repetirlo no llena la auditoría."""
    first = app.tokens(resource=API)
    app.refresh(first["refresh_token"])
    for _ in range(3):
        assert app.refresh(first["refresh_token"]).status_code == 400
    assert replays() == [("denied", "anonymous", app.user.pk, "refresh")]

    code = app.code(resource=API)
    assert app.token(code).status_code == 200
    for _ in range(3):
        assert app.token(code).status_code == 400
    assert replays()[1:] == [("denied", "anonymous", app.user.pk, "code")]
    event = AuditEvent.objects.filter(action="token.replayed").last()
    assert event is not None
    assert event.target_id == str(app.client.application_id)
    assert first["refresh_token"] not in str(event.metadata)


def test_a_withdrawn_refresh_token_is_not_a_replay(app: App) -> None:
    """La aplicación la revocó: que vuelva no dice que alguien la copiara."""
    token = app.tokens()["refresh_token"]
    app.revoke(token)
    assert app.refresh(token).status_code == 400
    assert app.refresh("x").status_code == 400
    assert replays() == []


def test_a_refresh_token_belongs_to_its_client(owner: User, app: App) -> None:
    other = App.create(owner, app.user, code="tareas")
    token = app.tokens()["refresh_token"]
    assert other.refresh(token).json()["error"] == "invalid_grant"
    assert app.refresh(token).status_code == 200


def test_a_frontend_refreshes_without_a_secret(owner: User, member: User) -> None:
    app = App.create(owner, member, kind=ClientKind.FRONTEND)
    token = app.tokens()["refresh_token"]
    assert app.refresh(token).status_code == 200


def test_a_refresh_token_dies_unused(app: App) -> None:
    token = app.tokens()["refresh_token"]
    lifetime = timedelta(seconds=oauth2_settings.REFRESH_TOKEN_EXPIRE_SECONDS)
    AccessToken.objects.update(expires=timezone.now() - lifetime)
    assert app.refresh(token).json()["error"] == "invalid_grant"


def test_repeating_a_code_revokes_what_it_gave(app: App) -> None:
    code = app.code(resource=API)
    data = app.token(code).json()
    assert app.token(code).json()["error"] == "invalid_grant"
    assert app.introspect(data["access_token"]).json() == {"active": False}
    assert app.refresh(data["refresh_token"]).json()["error"] == "invalid_grant"


def test_withdrawing_the_permission_ends_the_refresh(app: App) -> None:
    data = app.tokens()
    (grant,) = oidc.grants(app.user)
    oidc.revoke_consent(app.user, grant.consent.pk)
    assert app.refresh(data["refresh_token"]).json()["error"] == "invalid_grant"


@pytest.mark.django_db(transaction=True)
def test_two_refreshes_at_once_give_one_pair(app: App) -> None:
    token, workers = app.tokens()["refresh_token"], 4
    barrier = Barrier(workers)

    def refresh(_: int) -> int:
        barrier.wait()
        try:
            return int(app.refresh(token).status_code)
        finally:
            connection.close()

    with ThreadPoolExecutor(workers) as pool:
        answers = sorted(pool.map(refresh, range(workers)))
    assert answers[0] == 200
    assert set(answers[1:]) == {400}


# Revocación


def test_the_application_revokes_its_tokens(app: App) -> None:
    data = app.tokens(resource=API)
    assert app.revoke(data["refresh_token"]).status_code == 200
    assert app.refresh(data["refresh_token"]).json()["error"] == "invalid_grant"
    assert app.introspect(data["access_token"]).json() == {"active": False}
    again = app.tokens(resource=API)
    assert app.revoke(again["access_token"]).status_code == 200
    assert app.introspect(again["access_token"]).json() == {"active": False}
    # Lo desconocido también responde 200, sin cuerpo.
    answer = app.revoke("x")
    assert (answer.status_code, answer.content) == (200, b"")


def test_nobody_revokes_tokens_of_another(owner: User, app: App) -> None:
    other = App.create(owner, app.user, code="tareas")
    data = app.tokens(resource=API)
    other.revoke(data["refresh_token"])
    assert Http().post("/oauth/revoke", {"token": data["access_token"]}).status_code == 401
    assert app.introspect(data["access_token"]).json()["active"]
    assert RefreshToken.objects.get().revoked is None


# Salida


def logout(app: App, method: str = "get", **params: str) -> Any:
    if method == "get":
        return app.browser.get("/oauth/logout", params)
    return app.browser.post("/oauth/logout", {"decision": method}, query_params=params)


def test_the_application_sends_the_person_to_log_out(app: App) -> None:
    hint = app.tokens()["id_token"]
    params = {"id_token_hint": hint, "post_logout_redirect_uri": GOODBYE, "state": "s2"}
    page = logout(app, **params)
    assert page.status_code == 200
    assert "Has salido de Notas" in page.content.decode()
    # Sin confirmar, nada cambia: un enlace no basta.
    assert "_auth_user_id" in app.browser.session
    answer = logout(app, "logout", **params)
    assert answer.context["url"] == f"{GOODBYE}?state=s2"
    assert "_auth_user_id" not in app.browser.session
    assert AuditEvent.objects.filter(action="session.ended").exists()
    # Ya fuera, vuelve directamente.
    again = logout(app, **params)
    assert (again.status_code, again["Location"]) == (302, f"{GOODBYE}?state=s2")


def test_the_application_may_ask_by_post(app: App) -> None:
    """OpenID Connect obliga a admitirlo. Llega de otro sitio, sin el valor contra CSRF."""
    browser = Http(enforce_csrf_checks=True)
    browser.force_login(app.user)
    params = {"client_id": app.client.client_id, "post_logout_redirect_uri": GOODBYE}
    moved = browser.post("/oauth/logout", params | {"state": "s2"})
    assert moved.status_code == 303
    assert "Has salido de Notas" in browser.get(moved["Location"]).content.decode()
    # Sin ningún dato también es una petición de salida: pregunta.
    assert browser.post("/oauth/logout").status_code == 303
    # Otro sitio no puede responder por la persona, ponga los datos donde los ponga.
    for query in ({}, params):
        forged = browser.post("/oauth/logout", {"decision": "logout"}, query_params=query)
        assert forged.status_code == 403
    assert "_auth_user_id" in browser.session


def test_staying_keeps_the_session(app: App) -> None:
    params = {"client_id": app.client.client_id, "post_logout_redirect_uri": GOODBYE}
    assert logout(app, "stay", **params).context["url"] == GOODBYE
    assert "_auth_user_id" in app.browser.session
    assert logout(app, "stay").status_code == 200
    assert "_auth_user_id" in app.browser.session


@pytest.mark.parametrize(
    "params",
    [
        {"post_logout_redirect_uri": GOODBYE},
        {"client_id": "x", "post_logout_redirect_uri": GOODBYE},
        {"client_id": "\0"},
        {"client_id": "{client}", "post_logout_redirect_uri": "https://evil.example/"},
        {"client_id": "{client}", "post_logout_redirect_uri": GOODBYE + "/"},
        {"client_id": "{client}", "post_logout_redirect_uri": "https://app.example.org/callback"},
    ],
)
def test_there_is_no_open_redirect(app: App, params: dict[str, str]) -> None:
    values = {k: v.replace("{client}", app.client.client_id) for k, v in params.items()}
    for response in (logout(app, **values), logout(app, "logout", **values)):
        assert response.status_code == 400
        assert "No se puede continuar" in response.content.decode()
    assert "_auth_user_id" in app.browser.session


def test_the_hint_has_to_agree_with_the_client(owner: User, app: App) -> None:
    other = App.create(owner, app.user, code="tareas")
    hint = app.tokens()["id_token"]
    response = logout(app, id_token_hint=hint, client_id=other.client.client_id)
    assert response.status_code == 400
    # Una pista que no se puede comprobar se ignora.
    forged = hint[:-4] + ("AAAA" if not hint.endswith("AAAA") else "BBBB")
    page = logout(app, id_token_hint=forged, post_logout_redirect_uri=GOODBYE)
    assert page.status_code == 400
    assert logout(app, id_token_hint=forged).status_code == 200


def test_a_hint_signed_with_the_previous_key_still_counts(app: App) -> None:
    hint = app.tokens()["id_token"]
    signing.rotate()
    params = {"id_token_hint": hint, "post_logout_redirect_uri": GOODBYE}
    assert logout(app, "logout", **params).context["url"] == GOODBYE


# Canje desde el navegador (CORS)


def test_a_frontend_redeems_its_code_from_its_own_origin(owner: User, member: User) -> None:
    app = App.create(owner, member, kind=ClientKind.FRONTEND)
    origin = "https://app.example.org"

    answer = app.token(app.code(), origin=origin)

    assert answer.status_code == 200
    assert answer["Access-Control-Allow-Origin"] == origin
    assert "Access-Control-Allow-Credentials" not in answer
    assert "Origin" in answer["Vary"]
    # El error también se puede leer: si no, la página no sabría por qué falló.
    failed = app.token("otro", origin=origin)
    assert failed.status_code == 400
    assert failed["Access-Control-Allow-Origin"] == origin


@pytest.mark.parametrize(
    "origin",
    ["https://otra.example.org", "http://app.example.org", "https://app.example.org:8443", "null"],
)
def test_other_origins_get_no_cors(owner: User, member: User, origin: str) -> None:
    app = App.create(owner, member, kind=ClientKind.FRONTEND)

    answer = app.token(app.code(), origin=origin)

    assert "Access-Control-Allow-Origin" not in answer


def test_a_server_client_gets_no_cors(app: App) -> None:
    answer = app.token(app.code(), origin="https://app.example.org")

    assert answer.status_code == 200
    assert "Access-Control-Allow-Origin" not in answer
