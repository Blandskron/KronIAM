"""Cada proveedor: adónde se va, qué se le pide y cómo dice quién es la persona.

Un proveedor solo identifica. El correo que da sirve para crear una cuenta si responde de él
(``trusted``), nunca para encontrar una que ya existe.
"""

import hashlib
from collections.abc import Callable, Mapping
from dataclasses import dataclass, field
from typing import Any
from urllib.parse import urlsplit
from uuid import UUID

import requests
from allauth.socialaccount.adapter import get_adapter
from allauth.socialaccount.internal import jwtkit
from allauth.socialaccount.providers.oauth2.client import OAuth2Error
from django.conf import settings
from django.core.exceptions import ValidationError

from accounts.emails import normalize_email
from capabilities import catalog
from capabilities.definitions import CheckError, Values
from core import outbound

MICROSOFT = "https://login.microsoftonline.com"
# El inquilino de las cuentas personales de Microsoft.
PERSONAL = "9188040d-6c67-4c5b-b112-36a304b66dad"
OPENID = ("openid", "email", "profile")


class ProviderError(CheckError):
    """Lleva un código de ``FAILURES``: nunca lo que respondió el proveedor."""


@dataclass(frozen=True)
class Endpoints:
    authorize: str
    token: str
    issuer: str = ""
    # Cómo se identifica KronIAM al canjear: en la cabecera o en el cuerpo.
    basic: bool = False


@dataclass(frozen=True)
class Identity:
    issuer: str
    sub: str
    email: str = ""
    name: str = ""
    # Para que la persona reconozca qué cuenta vinculó.
    label: str = ""
    # El proveedor responde de ese correo.
    trusted: bool = False


@dataclass(frozen=True)
class Provider:
    code: str
    endpoints: Callable[[Values], Endpoints]
    # Con la respuesta del canje y el ``nonce`` que se envió.
    identify: Callable[[Values, Endpoints, Mapping[str, Any], str], Identity]
    # Clave única de la persona dentro del proveedor.
    uid: Callable[[Identity], str]
    scopes: tuple[str, ...] = OPENID
    extra: Mapping[str, str] = field(default_factory=dict)


# OpenID Connect


def _claims(values: Values, answer: Mapping[str, Any], issuer: str | None) -> dict[str, Any]:
    """El ID Token llega directo del proveedor por TLS: OpenID Connect no exige entonces mirar
    la firma (Core, 3.1.3.7). Audiencia, caducidad y emisor se comprueban siempre.
    """
    try:
        claims: dict[str, Any] = jwtkit.verify_and_decode(
            credential=answer.get("id_token") or "",
            keys_url="",
            issuer=issuer,
            audience=values["client_id"],
            lookup_kid=None,
            verify_signature=False,
        )
    except OAuth2Error:
        raise ProviderError("invalid") from None
    azp = claims.get("azp")
    if "exp" not in claims or azp not in (None, values["client_id"]):
        raise ProviderError("invalid")
    return claims


def _identity(claims: Mapping[str, Any], nonce: str, trusted: Callable[[str], bool]) -> Identity:
    sub = claims.get("sub")
    # El ``nonce`` no es secreto: comparar sin más basta.
    if claims.get("nonce") != nonce or not isinstance(sub, str) or not 0 < len(sub) <= 255:
        raise ProviderError("invalid")
    try:
        email = normalize_email(str(claims.get("email") or ""))
    except ValidationError:
        email = ""
    return Identity(
        issuer=str(claims.get("iss") or ""),
        sub=sub,
        email=email,
        name=str(claims.get("name") or "")[:150],
        label=email,
        trusted=bool(email) and trusted(email),
    )


# Google


def _google(values: Values, to: Endpoints, answer: Mapping[str, Any], nonce: str) -> Identity:
    claims = _claims(values, answer, to.issuer)
    verified = claims.get("email_verified") is True

    def trusted(email: str) -> bool:
        # Solo responde de Gmail y de los dominios que gestiona (``hd``).
        return verified and (email.endswith("@gmail.com") or bool(claims.get("hd")))

    return _identity(claims, nonce, trusted)


# Microsoft


def _microsoft_endpoints(values: Values) -> Endpoints:
    base = f"{MICROSOFT}/{values['tenant']}/oauth2/v2.0"
    return Endpoints(f"{base}/authorize", f"{base}/token")


def _microsoft(values: Values, to: Endpoints, answer: Mapping[str, Any], nonce: str) -> Identity:
    claims = _claims(values, answer, None)
    # Con varios inquilinos el emisor depende de cuál es la persona.
    tenant, chosen = str(claims.get("tid") or ""), values["tenant"]
    try:
        UUID(tenant)
    except ValueError:
        raise ProviderError("invalid") from None
    fits = {
        "common": True,
        "organizations": tenant != PERSONAL,
        "consumers": tenant == PERSONAL,
    }.get(chosen, tenant == chosen)
    if not fits or claims.get("iss") != f"{MICROSOFT}/{tenant}/v2.0":
        raise ProviderError("invalid")
    # Quien administra un inquilino escribe el correo que quiera: solo vale si Microsoft afirma
    # que el dueño del dominio está verificado, un claim opcional que se pide en su portal.
    verified = claims.get("xms_edov") in (True, 1, "1", "true")
    return _identity(claims, nonce, lambda email: verified)


# GitHub, que no es OpenID Connect


def _github(values: Values, to: Endpoints, answer: Mapping[str, Any], nonce: str) -> Identity:
    headers = {
        "Authorization": f"Bearer {answer['access_token']}",
        "Accept": "application/vnd.github+json",
    }
    data = _get_json("https://api.github.com/user", headers)
    number, login = data.get("id"), str(data.get("login") or "")
    if not isinstance(number, int) or isinstance(number, bool):
        raise ProviderError("invalid")
    # Sin correo: no responde del de nadie, así que ni se pide.
    return Identity("https://github.com", str(number), "", login[:150], login[:150])


# Cualquier otro con OpenID Connect


def discover(issuer: str) -> Endpoints:
    """Lee la configuración del proveedor. Nada de lo que diga lleva a la red privada."""
    parts = urlsplit(issuer)
    try:
        outbound.addresses(
            parts.hostname or "", parts.port or 443, settings.KRONIAM.private_providers
        )
    except outbound.PrivateAddressError:
        raise ProviderError("private") from None
    except OSError, UnicodeError:
        raise ProviderError("unreachable") from None
    data = _get_json(f"{issuer.rstrip('/')}/.well-known/openid-configuration", {}, "discovery")
    urls = [data.get("authorization_endpoint"), data.get("token_endpoint")]
    if data.get("issuer") != issuer or not all(is_https(url) for url in urls):
        raise ProviderError("discovery")
    methods = data.get("token_endpoint_auth_methods_supported") or ["client_secret_basic"]
    return Endpoints(str(urls[0]), str(urls[1]), issuer, basic="client_secret_post" not in methods)


def is_https(url: object) -> bool:
    if not isinstance(url, str) or not url.isascii() or not url.isprintable() or " " in url:
        return False
    try:
        parts = urlsplit(url)
        port = parts.port
    except ValueError:
        return False
    return (
        parts.scheme == "https"
        and bool(parts.hostname)
        and "@" not in parts.netloc
        and not parts.fragment
        and port != 0
    )


def _generic(values: Values, to: Endpoints, answer: Mapping[str, Any], nonce: str) -> Identity:
    claims = _claims(values, answer, to.issuer)
    verified, domains = claims.get("email_verified") is True, values["domains"].split()
    return _identity(claims, nonce, lambda email: verified and email.rpartition("@")[2] in domains)


def generic_uid(identity: Identity) -> str:
    """Con el emisor dentro: si se cambia de proveedor, un ``sub`` igual no es la misma persona."""
    return hashlib.sha256(f"{identity.issuer}\n{identity.sub}".encode()).hexdigest()


def _get_json(url: str, headers: Mapping[str, str], wrong: str = "invalid") -> dict[str, Any]:
    try:
        with get_adapter().get_requests_session() as session:
            response = session.get(url, headers=dict(headers))
    except requests.RequestException:
        raise ProviderError("unreachable") from None
    try:
        data = response.json() if response.status_code == 200 else None
    except ValueError:
        data = None
    if not isinstance(data, dict):
        raise ProviderError(wrong)
    return data


PROVIDERS: dict[str, Provider] = {
    provider.code: provider
    for provider in (
        Provider(
            catalog.GOOGLE,
            lambda values: Endpoints(
                "https://accounts.google.com/o/oauth2/v2/auth",
                "https://oauth2.googleapis.com/token",
                "https://accounts.google.com",
            ),
            _google,
            uid=lambda identity: identity.sub,
            # Siempre deja elegir la cuenta: en un equipo compartido entraría la de otro.
            extra={"prompt": "select_account"},
        ),
        Provider(
            catalog.MICROSOFT,
            _microsoft_endpoints,
            _microsoft,
            uid=lambda identity: f"{identity.issuer.split('/')[3]}:{identity.sub}",
            extra={"prompt": "select_account"},
        ),
        Provider(
            catalog.GITHUB,
            lambda values: Endpoints(
                "https://github.com/login/oauth/authorize",
                "https://github.com/login/oauth/access_token",
            ),
            _github,
            uid=lambda identity: identity.sub,
            scopes=(),
            extra={"prompt": "select_account"},
        ),
        Provider(
            catalog.OIDC, lambda values: discover(values["issuer"]), _generic, uid=generic_uid
        ),
    )
}


def for_issuer(issuer: str, sub: str) -> tuple[str, str] | None:
    """A qué proveedor y clave corresponde un vínculo de otro sistema, o ``None``."""
    identity = Identity(issuer, sub)
    if issuer == "https://accounts.google.com":
        code = catalog.GOOGLE
    elif issuer == "https://github.com":
        code = catalog.GITHUB
    elif issuer.startswith(f"{MICROSOFT}/") and issuer.endswith("/v2.0"):
        code = catalog.MICROSOFT
    elif is_https(issuer):
        code = catalog.OIDC
    else:
        return None
    return code, PROVIDERS[code].uid(identity)
