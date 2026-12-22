"""Google (T4-06), con un Google simulado: responde lo que cada prueba le pide."""

import re
import time
from collections.abc import Iterator
from dataclasses import dataclass, field, replace
from typing import Any
from urllib.parse import parse_qs, urlsplit

import jwt
import pytest
import requests
from allauth.socialaccount.models import SocialAccount, SocialToken
from authenticator import body, code, enroll, forget_uses
from conftest import PASSWORD
from django.test import Client
from pytest_django import Settings
from smtp_box import mailbox

from accounts.models import User
from accounts.sessions import AUTHENTICATED_AT
from audit.models import AuditEvent
from audit.services import CLI
from authorization import people
from authorization.models import RoleAssignment
from capabilities import services as capabilities
from capabilities.catalog import CATALOG, GOOGLE, SIGNUP
from capabilities.email import EMAIL
from capabilities.models import CapabilityState
from capabilities.services import CapabilityError, State
from organizations.models import Membership
from social_access.adapter import SocialAccessAdapter

pytestmark = pytest.mark.django_db
ORIGIN = "https://id.example.org"
CALLBACK = f"{ORIGIN}/login/with/google/callback/"
CLIENT_ID = "123-abc.apps.googleusercontent.com"
SECRET = "GOCSPX-un-secreto-de-prueba"
PAGE = f"/console/capabilities/{GOOGLE}/"


@dataclass
class Google:
    """Lo que Google contesta al canjear, y lo que se le mandó."""

    claims: dict[str, Any] = field(default_factory=dict)
    status: int = 200
    down: bool = False
    asked: list[dict[str, Any]] = field(default_factory=list)

    def request(self, method: str, url: str, **options: Any) -> requests.Response:
        assert (method, url) == ("POST", "https://oauth2.googleapis.com/token")
        if self.down:
            raise requests.ConnectionError("sin red")
        self.asked.append(options["data"])
        response = requests.Response()
        response.status_code = self.status
        response.headers["Content-Type"] = "application/json"
        token = jwt.encode(self.claims, "x" * 32, algorithm="HS256")
        text = f'{{"access_token": "ya29.secreto", "id_token": "{token}"}}'
        response._content = text.encode() if self.status == 200 else b'{"error": "invalid_client"}'
        return response


@pytest.fixture
def google(monkeypatch: pytest.MonkeyPatch, settings: Settings) -> Google:
    settings.KRONIAM = replace(settings.KRONIAM, public_url=ORIGIN)
    fake = Google()

    class Session:
        def __enter__(self) -> Google:
            return fake

        def __exit__(self, *_: object) -> None:
            pass

    monkeypatch.setattr(SocialAccessAdapter, "get_requests_session", lambda _: Session())
    return fake


@pytest.fixture
def active(google: Google, owner: User) -> Google:
    """Google ya probado y activo, sin pasar por la consola."""
    capability = CATALOG[GOOGLE]
    capabilities.add(capability, CLI)
    capabilities.configure(capability, {"client_id": CLIENT_ID, "client_secret": SECRET}, CLI)
    revision = CapabilityState.objects.get(code=GOOGLE).latest_id
    assert revision
    capabilities.finish_trial(capability, revision, "", CLI)
    capabilities.activate(capability, CLI)
    return google


@pytest.fixture
def browser(person: User) -> Client:
    client = Client()
    client.post("/login/", {"email": "eva@x.org", "password": PASSWORD})
    return client


def query(url: str) -> dict[str, str]:
    return {key: values[0] for key, values in parse_qs(urlsplit(url).query).items()}


def go(client: Client, path: str = "/login/with/google/", **form: str) -> dict[str, str]:
    """Pulsa el botón: lo que se le pide a Google."""
    response = client.post(path, form)
    url = response.context["url"]
    assert url.startswith("https://accounts.google.com/o/oauth2/v2/auth?")
    return query(url)


def come_back(client: Client, google: Google, asked: dict[str, str], **claims: Any) -> Any:
    now = int(time.time())
    google.claims = {
        "iss": "https://accounts.google.com",
        "aud": CLIENT_ID,
        "sub": "1001",
        "iat": now,
        "exp": now + 3600,
        "nonce": asked["nonce"],
        "email": "eva@gmail.com",
        "email_verified": True,
        "name": "Eva G",
    } | claims
    return client.get("/login/with/google/callback/", {"state": asked["state"], "code": "4/abc"})


def link_to(user: User, sub: str = "1001") -> None:
    SocialAccount.objects.create(user=user, provider=GOOGLE, uid=sub, extra_data={"label": ""})


def inside(client: Client) -> bool:
    return "_auth_user_id" in client.session


def fresh(client: Client) -> None:
    session = client.session
    session[AUTHENTICATED_AT] = int(time.time())
    session.save()


# Configurarlo


def test_nothing_of_google_exists_until_it_is_active(
    google: Google, owner: User, browser: Client
) -> None:
    assert Client().post("/login/with/google/").status_code == 404
    assert browser.post("/account/with/google/link/").status_code == 404
    assert "Google" not in body(Client().get("/login/"))
    assert "Google" not in body(browser.get("/account/"))


def test_the_assistant_from_start_to_finish(google: Google, owner_client: Client) -> None:
    fresh(owner_client)
    owner_client.post(f"{PAGE}add/")
    form = body(owner_client.get(f"{PAGE}configure/"))
    # La dirección exacta que hay que registrar, para copiarla.
    assert CALLBACK in form
    bad = owner_client.post(
        f"{PAGE}configure/", {"client_id": "123", "client_secret": "con espacio"}
    )
    assert "googleusercontent.com" in body(bad)
    owner_client.post(f"{PAGE}configure/", {"client_id": CLIENT_ID, "client_secret": SECRET})
    page = body(owner_client.get(PAGE))
    assert SECRET not in page
    assert "No crea usuarios" in page
    with pytest.raises(CapabilityError):
        capabilities.activate(CATALOG[GOOGLE], CLI)

    before = (User.objects.count(), SocialAccount.objects.count())
    asked = go(owner_client, f"{PAGE}check/")
    done = come_back(owner_client, google, asked, email="ana@x.org", sub="7")
    assert done["Location"] == PAGE
    page = body(owner_client.get(PAGE))
    assert "Funciona. Responde https://accounts.google.com por ana@x.org" in page
    assert "sin garantía sobre su correo" in page
    assert (User.objects.count(), SocialAccount.objects.count()) == before
    assert capabilities.status(CATALOG[GOOGLE]).state is State.READY
    owner_client.post(f"{PAGE}activate/")
    assert capabilities.status(CATALOG[GOOGLE]).state is State.ACTIVE
    assert "Entrar con Google" in body(Client().get("/login/"))


@pytest.mark.parametrize(
    ("change", "text"),
    [
        ({"status": 401}, "El proveedor rechaza los datos"),
        ({"down": True}, "No se puede conectar con el proveedor"),
    ],
)
def test_a_failed_trial_says_why_and_does_not_allow_activating(
    google: Google, owner_client: Client, change: dict[str, Any], text: str
) -> None:
    fresh(owner_client)
    capability = CATALOG[GOOGLE]
    capabilities.add(capability, CLI)
    capabilities.configure(capability, {"client_id": CLIENT_ID, "client_secret": SECRET}, CLI)
    asked = go(owner_client, f"{PAGE}check/")
    for name, value in change.items():
        setattr(google, name, value)
    come_back(owner_client, google, asked)
    page = body(owner_client.get(PAGE))
    assert text in page
    assert "invalid_client" not in page
    with pytest.raises(CapabilityError):
        capabilities.activate(capability, CLI)


def test_a_trial_only_counts_for_what_was_tried(google: Google, owner_client: Client) -> None:
    fresh(owner_client)
    capability = CATALOG[GOOGLE]
    capabilities.add(capability, CLI)
    capabilities.configure(capability, {"client_id": CLIENT_ID, "client_secret": SECRET}, CLI)
    asked = go(owner_client, f"{PAGE}check/")
    capabilities.configure(capability, {"client_id": f"9{CLIENT_ID}", "client_secret": SECRET}, CLI)
    come_back(owner_client, google, asked)
    assert "ha cambiado mientras tanto" in body(owner_client.get(PAGE))
    with pytest.raises(CapabilityError):
        capabilities.activate(capability, CLI)


# Entrar


def test_what_is_asked_and_what_is_exchanged(active: Google, person: User) -> None:
    link_to(person)
    client = Client()
    asked = go(client, next="/account/")
    assert asked["redirect_uri"] == CALLBACK
    assert asked["code_challenge_method"] == "S256"
    assert set(asked["scope"].split()) == {"openid", "email", "profile"}
    answer = come_back(client, active, asked)
    assert "/account/" in body(answer) + answer.get("Location", "")
    assert inside(client)
    (sent,) = active.asked
    assert sent["code_verifier"]
    assert sent["redirect_uri"] == CALLBACK
    event = AuditEvent.objects.filter(action="session.started", outcome="success").last()
    assert event
    assert event.metadata["via"] == GOOGLE
    # Nada de Google se guarda.
    assert not SocialToken.objects.exists()
    assert "ya29" not in str(list(SocialAccount.objects.values()))


def test_a_matching_email_never_links_nor_enters(active: Google, person: User) -> None:
    """Ni con el registro abierto, y no se dice que la cuenta exista."""
    User.objects.filter(pk=person.pk).update(email="eva@gmail.com")
    client = Client()
    known = come_back(client, active, go(client))
    unknown = come_back(client, active, go(client), email="nadie@gmail.com", sub="2")
    assert (known.status_code, unknown.status_code) == (400, 400)
    assert known.context["text"] == unknown.context["text"]
    assert not inside(client)
    assert not SocialAccount.objects.exists()


def test_it_goes_by_sub_even_if_the_email_changes(active: Google, person: User) -> None:
    link_to(person)
    client = Client()
    come_back(client, active, go(client), email="otra@gmail.com")
    assert client.session["_auth_user_id"] == str(person.pk)
    stranger = Client()
    come_back(stranger, active, go(stranger), sub="1002")
    assert not inside(stranger)


@pytest.mark.parametrize(
    "claims",
    [
        {"nonce": "otro"},
        {"nonce": None},
        {"aud": "otra.apps.googleusercontent.com"},
        {"iss": "https://malo.example"},
        {"exp": 1000},
        {"sub": ""},
        {"sub": None},
    ],
)
def test_an_identity_that_does_not_fit_is_rejected(
    active: Google, person: User, claims: dict[str, Any]
) -> None:
    link_to(person)
    client = Client()
    assert come_back(client, active, go(client), **claims).status_code == 400
    assert not inside(client)


def test_only_the_browser_that_started_can_finish(active: Google, person: User) -> None:
    link_to(person)
    client, other = Client(), Client()
    asked = go(client)
    assert come_back(other, active, asked).status_code == 400
    assert come_back(client, active, asked | {"state": "otro"}).status_code == 400
    # El fallo la consume.
    assert come_back(client, active, asked).status_code == 400
    asked = go(client)
    come_back(client, active, asked)
    assert inside(client)
    assert come_back(client, active, asked).status_code == 400

    late = Client()
    asked = go(late)
    session = late.session
    session["social_flow"] = session["social_flow"] | {"at": time.time() - 601}
    session.save()
    assert come_back(late, active, asked).status_code == 400
    assert not inside(late)


def test_cancelling_in_google_is_not_a_failure_of_the_server(active: Google) -> None:
    client = Client()
    asked = go(client)
    answer = client.get(
        "/login/with/google/callback/", {"state": asked["state"], "error": "access_denied"}
    )
    assert answer.status_code == 400
    assert "No se completó" in body(answer)


def test_a_suspended_person_does_not_enter(active: Google, person: User) -> None:
    link_to(person)
    User.objects.filter(pk=person.pk).update(status=User.Status.SUSPENDED)
    client = Client()
    assert come_back(client, active, go(client)).status_code == 400
    assert not inside(client)


def test_google_also_asks_for_the_second_factor(
    active: Google, person: User, browser: Client
) -> None:
    secret, _ = enroll(browser)
    forget_uses(person)
    link_to(person)
    client = Client()
    answer = come_back(client, active, go(client, next="/account/"))
    assert answer["Location"] == "/login/second-factor/"
    assert not inside(client)
    answer = client.post("/login/second-factor/", {"code": code(secret)})
    assert answer["Location"] == "/account/"


def test_starting_is_limited(active: Google) -> None:
    client = Client()
    for _ in range(30):
        go(client)
    blocked = client.post("/login/with/google/")
    assert blocked.status_code == 429
    assert int(blocked["Retry-After"]) > 0


# Registrarse


@pytest.fixture
def signup(active: Google) -> Iterator[Google]:
    with mailbox() as found:
        values = {"host": "127.0.0.1", "port": str(found.port), "security": "none"}
        capabilities.add(EMAIL, CLI)
        capabilities.configure(EMAIL, values | {"sender": "iam@example.org"}, CLI)
        assert capabilities.check(EMAIL, CLI, "ana@x.org") == ""
        capabilities.activate(EMAIL, CLI)
        capabilities.add(CATALOG[SIGNUP], CLI)
        capabilities.activate(CATALOG[SIGNUP], CLI)
        yield active


def test_open_signup_creates_an_account_without_roles(signup: Google, owner: User) -> None:
    client = Client()
    come_back(client, signup, go(client), email="Nueva@gmail.com")
    user = User.objects.get(email="nueva@gmail.com")
    assert client.session["_auth_user_id"] == str(user.pk)
    assert user.status == User.Status.ACTIVE
    assert not user.has_usable_password()
    assert user.email_verified_at
    assert Membership.objects.across_organizations().filter(user=user).count() == 1
    assert not RoleAssignment.objects.across_organizations().filter(user=user).exists()
    assert "Tu cuenta no tiene contraseña" in body(client.get("/account/"))


@pytest.mark.parametrize(
    ("claims", "created"),
    [
        ({"email": "x@empresa.org", "hd": "empresa.org"}, True),
        ({"email": "x@empresa.org"}, False),
        ({"email": "x@gmail.com", "email_verified": False}, False),
        ({"email": "x@gmail.com", "email_verified": "true"}, False),
        ({"email": "eva@x.org", "hd": "x.org"}, False),
    ],
)
def test_signup_trusts_only_what_google_answers_for(
    signup: Google, person: User, claims: dict[str, Any], created: bool
) -> None:
    before = User.objects.count()
    client = Client()
    come_back(client, signup, go(client), **claims)
    assert User.objects.count() == before + created
    assert inside(client) is created


def test_who_has_no_password_enters_again_instead(signup: Google) -> None:
    client = Client()
    come_back(client, signup, go(client))
    session = client.session
    session[AUTHENTICATED_AT] = int(time.time()) - 3600
    session.save()
    # No puede desvincular: se quedaría sin forma de entrar.
    assert "Fija antes una contraseña" in body(client.post("/account/with/google/unlink/"))
    assert SocialAccount.objects.count() == 1
    assert client.get("/account/second-factor/")["Location"].startswith("/login/")
    assert not inside(client)
    come_back(client, signup, go(client))
    enroll(client)
    assert client.get("/account/").status_code == 200


# Vincular


def test_linking_and_unlinking(active: Google, browser: Client, person: User) -> None:
    session = browser.session
    session[AUTHENTICATED_AT] = int(time.time()) - 3600
    session.save()
    assert "Confirma que eres tú" in body(browser.post("/account/with/google/link/"))
    fresh(browser)
    answer = come_back(browser, active, go(browser, "/account/with/google/link/"))
    assert answer["Location"] == "/account/"
    assert SocialAccount.objects.get().user_id == person.pk
    assert "vinculada (eva@gmail.com)" in body(browser.get("/account/"))
    assert (
        come_back(browser, active, go(browser, "/account/with/google/link/"), sub="2").status_code
        == 400
    )
    client = Client()
    come_back(client, active, go(client))
    assert inside(client)

    browser.post("/account/with/google/unlink/")
    assert not SocialAccount.objects.exists()
    actions = set(AuditEvent.objects.values_list("action", flat=True))
    assert {"external.linked", "external.unlinked"} <= actions


def test_a_google_account_belongs_to_one_person(
    active: Google, browser: Client, owner: User
) -> None:
    link_to(owner)
    answer = come_back(browser, active, go(browser, "/account/with/google/link/"))
    assert "ya está vinculada" in body(answer)
    assert SocialAccount.objects.get().user_id == owner.pk


def test_the_return_belongs_to_the_session_that_asked(
    active: Google, browser: Client, owner: User
) -> None:
    """Si cambia quién tiene la sesión, no se vincula a la nueva."""
    asked = go(browser, "/account/with/google/link/")
    flow = browser.session["social_flow"]
    browser.force_login(owner)
    session = browser.session
    session["social_flow"] = flow
    session.save()
    assert come_back(browser, active, asked).status_code == 400
    assert not SocialAccount.objects.exists()


# No dejar a nadie fuera


def test_google_stays_while_the_only_owner_depends_on_it(active: Google, owner: User) -> None:
    link_to(owner)
    owner.set_unusable_password()
    owner.save()
    with pytest.raises(CapabilityError, match="Ningún propietario podría entrar"):
        capabilities.deactivate(CATALOG[GOOGLE], CLI)
    assert capabilities.in_use(GOOGLE)
    owner.set_password(PASSWORD)
    owner.save()
    capabilities.deactivate(CATALOG[GOOGLE], CLI)
    assert not capabilities.in_use(GOOGLE)


def test_deleting_someone_frees_their_google_account(
    active: Google, owner: User, person: User
) -> None:
    link_to(person)
    people.delete(owner, person)
    assert not SocialAccount.objects.exists()


def test_no_page_mentions_the_secret(active: Google, owner_client: Client) -> None:
    fresh(owner_client)
    for path in (PAGE, f"{PAGE}configure/", "/console/audit/"):
        assert not re.search(re.escape(SECRET), body(owner_client.get(path)))
