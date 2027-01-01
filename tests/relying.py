"""Una aplicación que usa KronIAM y el navegador de su usuario."""

import base64
import hashlib
import json
from typing import Any
from urllib.parse import parse_qs, urlsplit

from django.test import Client as Http
from jwcrypto import jwk, jwt

from accounts.models import User
from applications.models import Client
from applications.services import ClientKind, add_client, register
from organizations.models import Organization

ISSUER = "https://id.example.org"
CALLBACK = "https://app.example.org/callback"
GOODBYE = "https://app.example.org/goodbye"
VERIFIER = "v" * 64
# Para ``kroniam shell``: registra una aplicación y escribe el identificador y el secreto.
REGISTER = """
from accounts.models import User
from applications.services import ClientKind, add_client, register
from installation.models import InstallationState
from organizations.models import Organization
InstallationState.objects.update(public_url={origin!r})
ana = User.objects.get()
notes = register(ana, Organization.objects.get(), "notas", "Notas")
client, secret = add_client(ana, notes, "Web", ClientKind.WEB, [{callback!r}])
print(client.client_id, secret)
"""


def challenge(verifier: str = VERIFIER) -> str:
    return base64.urlsafe_b64encode(hashlib.sha256(verifier.encode()).digest()).decode().rstrip("=")


def params_of(response: Any) -> dict[str, str]:
    """Lo que recibe la aplicación, tras una redirección o la página que deja el sitio."""
    url = response["Location"] if response.status_code == 302 else response.context["url"]
    return {key: values[0] for key, values in parse_qs(urlsplit(url).query).items()}


def ask_as(client: Client, secret: str, resource: str | None = f"{ISSUER}/api/v1/") -> Any:
    """Un servicio o un agente pide su token: por defecto, para administrar KronIAM."""
    values = {"grant_type": "client_credentials", "client_id": client.client_id}
    values |= {"client_secret": secret} | ({"resource": resource} if resource else {})
    return Http().post("/oauth/token", values)


class App:
    def __init__(self, client: Client, secret: str, user: User) -> None:
        self.client, self.secret, self.user = client, secret, user
        self.browser = Http()
        self.browser.force_login(user)

    @classmethod
    def create(
        cls,
        owner: User,
        user: User,
        code: str = "notas",
        kind: ClientKind = ClientKind.WEB,
        resource: str = "",
    ) -> App:
        organization = Organization.objects.get(is_default=True)
        application = register(owner, organization, code, code.title(), resource)
        client, secret = add_client(owner, application, "Web", kind, [CALLBACK], [GOODBYE])
        return cls(client, secret, user)

    def credentials(self) -> dict[str, str]:
        return {"client_id": self.client.client_id, "client_secret": self.secret}

    def query(self, **changes: str | None) -> dict[str, str]:
        values = {
            "client_id": self.client.client_id,
            "response_type": "code",
            "redirect_uri": CALLBACK,
            "scope": "openid",
            "state": "s1",
            "nonce": "n1",
            "code_challenge": challenge(),
            "code_challenge_method": "S256",
        } | changes
        return {key: value for key, value in values.items() if value is not None}

    def ask(self, **changes: str | None) -> Any:
        return self.browser.get("/oauth/authorize", self.query(**changes))

    def decide(
        self, decision: str = "allow", organization: object = None, **changes: str | None
    ) -> Any:
        form = {"decision": decision}
        if organization is not None:
            form["organization"] = str(organization)
        return self.browser.post("/oauth/authorize", form, query_params=self.query(**changes))

    def code(self, **changes: str | None) -> str:
        return params_of(self.decide("allow", **changes))["code"]

    def code_for(self, organization: object, **changes: str | None) -> str:
        """El código de un acceso por esa organización, elegida en el permiso."""
        return params_of(self.decide("allow", organization.pk, **changes))["code"]  # type: ignore[attr-defined]

    def token(self, code: str, origin: str | None = None, **changes: str | None) -> Any:
        values = {
            "grant_type": "authorization_code",
            "client_id": self.client.client_id,
            "client_secret": self.secret or None,
            "code": code,
            "redirect_uri": CALLBACK,
            "code_verifier": VERIFIER,
        } | changes
        data = {k: v for k, v in values.items() if v is not None}
        headers = {"Origin": origin} if origin else {}
        return Http().post("/oauth/token", data, headers=headers)

    def tokens(self, **changes: str | None) -> dict[str, Any]:
        response = self.token(self.code(**changes))
        assert response.status_code == 200, response.content
        data: dict[str, Any] = response.json()
        return data

    def userinfo(self, token: str) -> Any:
        return Http().get("/oauth/userinfo", headers={"Authorization": f"Bearer {token}"})

    def refresh(self, token: str, **changes: str | None) -> Any:
        values = {
            "grant_type": "refresh_token",
            "refresh_token": token,
            "client_id": self.client.client_id,
            "client_secret": self.secret or None,
        } | changes
        return Http().post("/oauth/token", {k: v for k, v in values.items() if v is not None})

    def introspect(self, token: str) -> Any:
        return Http().post("/oauth/introspect", {"token": token, **self.credentials()})

    def revoke(self, token: str) -> Any:
        values = {"token": token, **self.credentials()}
        return Http().post("/oauth/revoke", {k: v for k, v in values.items() if v})


def claims_of(id_token: str) -> tuple[dict[str, Any], dict[str, Any]]:
    """Cabecera y contenido, si la firma vale con las claves publicadas."""
    keys = jwk.JWKSet.from_json(Http().get("/oauth/jwks.json").content.decode())
    token = jwt.JWT(jwt=id_token, key=keys, algs=["RS256"])
    return json.loads(token.header), json.loads(token.claims)
