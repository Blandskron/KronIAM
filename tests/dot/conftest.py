import base64
import hashlib
from urllib.parse import parse_qs, urlsplit

import pytest
from django.conf import settings as django_settings
from django.test import Client as Http

# Con los ajustes del producto no hay DOT instalado.
PROOF = django_settings.ROOT_URLCONF == "dot.urls"
collect_ignore_glob = [] if PROOF else ["test_*.py"]

VERIFIER = "v" * 64
CALLBACK = "https://app.example.org/callback"
API = "https://api.example.org/v1"
OTHER = "https://otra.example.org"


def challenge(verifier=VERIFIER):
    return base64.urlsafe_b64encode(hashlib.sha256(verifier.encode()).digest()).decode().rstrip("=")


def params_of(url):
    return {key: values[0] for key, values in parse_qs(urlsplit(url).query).items()}


class App:
    """Una aplicación que usa KronIAM y el navegador de su usuario."""

    def __init__(self, client, secret, user, extended):
        self.client, self.secret, self.user = client, secret, user
        self.prefix = "/extended" if extended else "/oauth"
        self.browser = Http()
        self.browser.force_login(user)

    def query(self, **changes):
        values = {
            "client_id": self.client.client_id,
            "response_type": "code",
            "redirect_uri": CALLBACK,
            "scope": "openid",
            "state": "s1",
            "nonce": "n1",
            "resource": API,
            "code_challenge": challenge(),
            "code_challenge_method": "S256",
        } | changes
        return {key: value for key, value in values.items() if value is not None}

    def authorize(self, **changes):
        """Lo que recibe la aplicación en su retorno tras aceptar el usuario."""
        data = self.query(**changes)
        if isinstance(data.get("resource"), list):
            data["resource"] = " ".join(data["resource"])
        return self.browser.post(f"{self.prefix}/authorize", data | {"allow": "on"})

    def code(self, **changes):
        response = self.authorize(**changes)
        assert response.status_code == 302, response.content
        return params_of(response["Location"])["code"]

    def token(self, **data):
        return Http().post(
            f"{self.prefix}/token",
            {"client_id": self.client.client_id, "client_secret": self.secret} | data,
        )

    def redeem(self, code, **changes):
        data = {"code": code, "redirect_uri": CALLBACK, "code_verifier": VERIFIER} | changes
        return self.token(grant_type="authorization_code", **data)

    def tokens(self, **changes):
        response = self.redeem(self.code(**changes))
        assert response.status_code == 200, response.content
        return response.json()

    def refresh(self, token, **data):
        return self.token(grant_type="refresh_token", refresh_token=token, **data)

    def introspect(self, token):
        basic = base64.b64encode(f"{self.client.client_id}:{self.secret}".encode()).decode()
        return Http().post(
            f"{self.prefix}/introspect", {"token": token}, HTTP_AUTHORIZATION=f"Basic {basic}"
        )


@pytest.fixture(autouse=True)
def initialized(owner):
    """Sin inicializar, KronIAM responde 503 a todo."""


@pytest.fixture
def configure(settings):
    """Cambia ajustes de DOT durante la prueba."""
    from dot.settings import Lazy

    def change(**values):
        settings.OAUTH2_PROVIDER = Lazy({**settings.OAUTH2_PROVIDER, **values})

    return change


@pytest.fixture
def new_app(person):
    from dot.models import Client
    from organizations.models import Organization

    def create(extended=False, resources=(API,), **fields):
        client = Client(
            name="App",
            organization=Organization.objects.get(),
            client_type=Client.CLIENT_CONFIDENTIAL,
            authorization_grant_type=Client.GRANT_AUTHORIZATION_CODE,
            algorithm=Client.RS256_ALGORITHM,
            redirect_uris=CALLBACK,
            resources=list(resources),
        )
        for name, value in fields.items():
            setattr(client, name, value)
        secret = client.client_secret
        client.full_clean()
        client.save()
        return App(client, secret, person, extended)

    return create


@pytest.fixture
def stock(new_app):
    """DOT tal como viene, con los ajustes seguros."""
    return new_app()


@pytest.fixture
def extended(new_app, configure):
    """DOT con las clases de ``dot.extension``."""
    configure(OAUTH2_VALIDATOR_CLASS="dot.extension.Validator")
    return new_app(extended=True)
