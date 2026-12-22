"""Ida y vuelta a Google con OpenID Connect: código, PKCE, ``state`` y ``nonce``.

El intercambio y la lectura del ID Token son de allauth (ADR-06). No se guarda ningún token
de Google: solo interesa quién es la persona.
"""

import secrets
import time
from dataclasses import dataclass
from datetime import timedelta
from types import SimpleNamespace
from typing import Any

import requests
from allauth.socialaccount.providers.google.views import GoogleOAuth2Adapter, _verify_and_decode
from allauth.socialaccount.providers.oauth2.client import OAuth2Client, OAuth2Error
from allauth.socialaccount.providers.oauth2.utils import generate_code_challenge
from django.core.exceptions import ValidationError
from django.http import HttpRequest
from django.urls import reverse

from accounts.attempts import spend_attempt
from accounts.emails import normalize_email
from accounts.models import User
from accounts.services import client_address
from capabilities.definitions import Values
from core.limits import Limit
from installation.services import public_url

LIFETIME = timedelta(minutes=10)
CLIENT_LIMIT = Limit("social_access.client", 30, timedelta(minutes=15))
# Lo que el navegador que empezó guarda en su sesión.
FLOW = "google_flow"

FAILURES = {
    "cancelled": "No se completó el acceso en Google.",
    "rejected": "Google rechaza los datos. Revisa el ID, el secreto y la URI de redirección.",
    "unreachable": "No se puede conectar con Google desde el servidor.",
    "invalid": "Google respondió algo que no se puede comprobar. Vuelve a probar.",
}


class GoogleError(Exception):
    """Lleva un código de ``FAILURES``: nunca lo que respondió Google."""

    def __init__(self, reason: str) -> None:
        super().__init__(reason)
        self.reason = reason


@dataclass(frozen=True)
class Flow:
    # ``login``, ``link`` o ``trial``.
    purpose: str
    # A dónde seguir, o la revisión que se prueba.
    target: str
    user: str
    nonce: str
    verifier: str


@dataclass(frozen=True)
class Identity:
    issuer: str
    sub: str
    email: str
    name: str
    # Google responde de ese correo: es de Gmail o de un dominio que gestiona.
    trusted: bool


def callback_url() -> str:
    return f"{public_url()}{reverse('google-callback')}"


def start(request: HttpRequest, purpose: str, values: Values, target: str = "/") -> str:
    """La dirección de Google a la que hay que ir."""
    spend_attempt(CLIENT_LIMIT, client_address(request))
    state, nonce = secrets.token_urlsafe(32), secrets.token_urlsafe(32)
    pkce = generate_code_challenge()
    request.session[FLOW] = {
        "state": state,
        "at": time.time(),
        "flow": {
            "purpose": purpose,
            "target": target,
            "user": str(request.user.pk) if isinstance(request.user, User) else "",
            "nonce": nonce,
            "verifier": pkce.pop("code_verifier"),
        },
    }
    client = _client(request, values)
    client.state = state
    # Siempre deja elegir la cuenta: en un equipo compartido entraría la de otro.
    extra = {**pkce, "nonce": nonce, "prompt": "select_account"}
    url: str = client.get_redirect_url(
        GoogleOAuth2Adapter.authorize_url, ["openid", "email", "profile"], extra
    )
    return url


def returned(request: HttpRequest) -> Flow | None:
    """Lo que empezó este navegador, una sola vez. ``None`` si la vuelta no es suya."""
    kept: dict[str, Any] | None = request.session.pop(FLOW, None)
    if kept is None or time.time() - kept["at"] > LIFETIME.total_seconds():
        return None
    state = request.GET.get("state", "")
    if not secrets.compare_digest(state.encode(), kept["state"].encode()):
        return None
    return Flow(**kept["flow"])


def identify(request: HttpRequest, flow: Flow, values: Values) -> Identity:
    """Canjea el código. Habla con Google, así que no puede ir dentro de una transacción."""
    code = request.GET.get("code", "")
    if not code or "error" in request.GET:
        raise GoogleError("cancelled")
    try:
        answer = _client(request, values).get_access_token(code, pkce_code_verifier=flow.verifier)
    except OAuth2Error:
        raise GoogleError("rejected") from None
    except requests.RequestException:
        raise GoogleError("unreachable") from None
    try:
        # Llega directo de Google por TLS: OpenID Connect no exige entonces mirar la firma
        # (Core, 3.1.3.7). Emisor, audiencia y caducidad se comprueban siempre.
        claims = _verify_and_decode(
            app=SimpleNamespace(client_id=values["client_id"]),
            credential=answer.get("id_token") or "",
            verify_signature=False,
        )
    except OAuth2Error:
        raise GoogleError("invalid") from None
    nonce, sub = claims.get("nonce"), claims.get("sub")
    if not isinstance(nonce, str) or not secrets.compare_digest(
        nonce.encode(), flow.nonce.encode()
    ):
        raise GoogleError("invalid")
    if not isinstance(sub, str) or not 0 < len(sub) <= 191:
        raise GoogleError("invalid")
    try:
        email = normalize_email(str(claims.get("email") or ""))
    except ValidationError:
        email = ""
    verified = claims.get("email_verified") is True and bool(email)
    return Identity(
        issuer=str(claims["iss"]),
        sub=sub,
        email=email,
        name=str(claims.get("name") or "")[:150],
        trusted=verified and (email.endswith("@gmail.com") or bool(claims.get("hd"))),
    )


def _client(request: HttpRequest, values: Values) -> Any:
    return OAuth2Client(
        request,
        values["client_id"],
        values["client_secret"],
        "POST",
        GoogleOAuth2Adapter.access_token_url,
        callback_url(),
    )
