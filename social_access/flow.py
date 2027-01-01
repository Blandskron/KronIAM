"""Ida y vuelta a un proveedor: código, PKCE, ``state`` y ``nonce``.

El canje y la lectura del ID Token son de allauth (ADR-06). No se guarda ningún token del
proveedor: solo interesa quién es la persona.
"""

import secrets
import time
from dataclasses import dataclass
from datetime import timedelta
from typing import Any
from urllib.parse import quote

import requests
from allauth.socialaccount.providers.oauth2.client import OAuth2Client, OAuth2Error
from allauth.socialaccount.providers.oauth2.utils import generate_code_challenge
from django.http import HttpRequest
from django.urls import reverse

from accounts.attempts import spend_attempt
from accounts.models import User
from accounts.services import client_address
from capabilities.definitions import Values
from core.limits import Limit
from installation.services import public_url
from social_access.providers import PROVIDERS, Endpoints, Identity, Provider, ProviderError

LIFETIME = timedelta(minutes=10)
CLIENT_LIMIT = Limit("social_access.client", 30, timedelta(minutes=15))
# Lo que el navegador que empezó guarda en su sesión.
FLOW = "social_flow"

FAILURES = {
    "cancelled": "No se completó el acceso en el proveedor.",
    "rejected": "El proveedor rechaza los datos. Revisa ID, secreto y dirección de vuelta.",
    "unreachable": "No se puede conectar con el proveedor desde el servidor.",
    "invalid": "El proveedor respondió algo que no se puede comprobar. Vuelve a probar.",
    "discovery": "En esa dirección no hay un proveedor OpenID Connect con ese mismo emisor.",
    "private": (
        "El emisor está en una red privada. Si es tuyo, añade su nombre a "
        "KRONIAM_PRIVATE_PROVIDERS en el despliegue."
    ),
}


@dataclass(frozen=True)
class Flow:
    provider: str
    # ``login``, ``link`` o ``trial``.
    purpose: str
    # A dónde seguir, o la revisión que se prueba.
    target: str
    user: str
    nonce: str
    verifier: str
    # Con un front propio, su ruta: ahí se vuelve, y no a las páginas de KronIAM.
    front: str = ""


def callback_url(code: str) -> str:
    return f"{public_url()}{reverse('external-callback', args=[code])}"


def start(request: HttpRequest, code: str, purpose: str, values: Values, target: str = "/") -> str:
    """La dirección del proveedor a la que hay que ir."""
    spend_attempt(CLIENT_LIMIT, client_address(request))
    provider = PROVIDERS[code]
    endpoints = provider.endpoints(values)
    state, nonce = secrets.token_urlsafe(32), secrets.token_urlsafe(32)
    pkce = generate_code_challenge()
    request.session[FLOW] = {
        "state": state,
        "at": time.time(),
        "flow": {
            "provider": code,
            "purpose": purpose,
            "target": target,
            "user": str(request.user.pk) if isinstance(request.user, User) else "",
            "nonce": nonce,
            "verifier": pkce.pop("code_verifier"),
        },
    }
    client = _client(request, provider, endpoints, values)
    client.state = state
    extra = {**pkce, **provider.extra}
    if "openid" in provider.scopes:
        extra["nonce"] = nonce
    url: str = client.get_redirect_url(endpoints.authorize, provider.scopes, extra)
    if "?" in endpoints.authorize:
        # allauth supone que la dirección no trae ya una consulta.
        url = f"{endpoints.authorize}&{url.removeprefix(endpoints.authorize + '?')}"
    return url


def return_to(request: HttpRequest, front: str) -> None:
    """Lo que acaba de empezar lo pidió un front propio, y vuelve a esa ruta suya."""
    kept: dict[str, Any] = request.session[FLOW]
    request.session[FLOW] = kept | {"flow": kept["flow"] | {"front": front}}


def returned(request: HttpRequest, code: str) -> Flow | None:
    """Lo que empezó este navegador, una sola vez. ``None`` si la vuelta no es suya."""
    kept: dict[str, Any] | None = request.session.pop(FLOW, None)
    if kept is None or time.time() - kept["at"] > LIFETIME.total_seconds():
        return None
    state = request.GET.get("state", "")
    if not secrets.compare_digest(state.encode(), kept["state"].encode()):
        return None
    flow = Flow(**kept["flow"])
    # Cada proveedor tiene su vuelta: uno no puede responder por otro.
    return flow if flow.provider == code else None


def identify(request: HttpRequest, flow: Flow, values: Values) -> Identity:
    """Canjea el código. Habla con el proveedor: no puede ir dentro de una transacción."""
    code = request.GET.get("code", "")
    if not code or "error" in request.GET:
        raise ProviderError("cancelled")
    provider = PROVIDERS[flow.provider]
    endpoints = provider.endpoints(values)
    if endpoints.issuer and request.GET.get("iss", endpoints.issuer) != endpoints.issuer:
        # RFC 9207: responde otro.
        raise ProviderError("invalid")
    client = _client(request, provider, endpoints, values, exchange=True)
    try:
        answer = client.get_access_token(code, pkce_code_verifier=flow.verifier)
    except OAuth2Error, ValueError, KeyError:
        raise ProviderError("rejected") from None
    except requests.RequestException:
        raise ProviderError("unreachable") from None
    return provider.identify(values, endpoints, answer, flow.nonce)


def _client(
    request: HttpRequest,
    provider: Provider,
    endpoints: Endpoints,
    values: Values,
    *,
    exchange: bool = False,
) -> Any:
    client_id, secret = values["client_id"], values["client_secret"]
    if exchange and endpoints.basic:
        # En la cabecera van codificados (RFC 6749, 2.3.1).
        client_id, secret = quote(client_id, safe=""), quote(secret, safe="")
    return OAuth2Client(
        request,
        client_id,
        secret,
        "POST",
        endpoints.token,
        callback_url(provider.code),
        headers={"Accept": "application/json"},
        basic_auth=endpoints.basic,
    )
