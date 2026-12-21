"""Extremos de OAuth 2.0 y OpenID Connect. El protocolo lo resuelven oauthlib y DOT."""

import json
import re
import time
from collections.abc import Callable
from datetime import UTC, datetime
from functools import lru_cache, wraps
from typing import Any
from urllib.parse import urlsplit

from django.db import transaction
from django.http import (
    Http404,
    HttpRequest,
    HttpResponse,
    HttpResponseRedirect,
    JsonResponse,
    QueryDict,
)
from django.shortcuts import render
from django.urls import reverse
from django.views.decorators.csrf import csrf_exempt
from django.views.decorators.http import require_POST, require_safe
from oauth2_provider.exceptions import FatalClientError, OAuthToolkitError
from oauth2_provider.oauth2_backends import OAuthLibCore
from oauthlib.common import add_params_to_uri
from oauthlib.oauth2.rfc6749 import errors
from oauthlib.openid.connect.core.exceptions import ConsentRequired, LoginRequired

from accounts.confirmation import confirm
from accounts.models import User
from accounts.services import logged_in
from accounts.sessions import AUTHENTICATED_AT
from accounts.views import form_view
from applications.models import Client
from applications.services import can_enter
from core import signing
from core.access import ask_to_log_in, public
from core.http import leave
from installation.services import public_url
from oidc import services
from oidc.models import AuthorizationCode
from oidc.settings import SCOPES
from oidc.validator import Validator, target_error

# Lo que cabe en la base: PostgreSQL no recorta, falla.
NONCE_LENGTH = 255
PROMPTS = {"none", "login", "consent", "select_account"}


def issuer_required(view: Callable[..., HttpResponse]) -> Callable[..., HttpResponse]:
    """Sin URL pública no hay emisor: el proveedor no existe todavía."""

    @wraps(view)
    def wrapper(request: HttpRequest) -> HttpResponse:
        if public_url() is None:
            raise Http404
        return view(request)

    return wrapper


@lru_cache(maxsize=1)
def core() -> Any:
    return OAuthLibCore()


# Descubrimiento


@public
@require_safe
@issuer_required
def metadata(request: HttpRequest) -> HttpResponse:
    """OpenID Connect Discovery y RFC 8414, que comparten nombres: un solo contenido."""
    issuer = public_url() or ""
    names = {
        "authorization_endpoint": "oidc-authorize",
        "token_endpoint": "oidc-token",
        "userinfo_endpoint": "oidc-userinfo",
        "jwks_uri": "oidc-jwks",
    }
    return _shared(
        {
            "issuer": issuer,
            **{name: issuer + reverse(view) for name, view in names.items()},
            "response_types_supported": ["code"],
            "response_modes_supported": ["query"],
            "grant_types_supported": ["authorization_code"],
            "code_challenge_methods_supported": ["S256"],
            "token_endpoint_auth_methods_supported": [
                "client_secret_basic",
                "client_secret_post",
                "none",
            ],
            "authorization_response_iss_parameter_supported": True,
            "subject_types_supported": ["public"],
            "id_token_signing_alg_values_supported": ["RS256"],
            "scopes_supported": list(SCOPES),
            "claims_supported": [
                *("iss", "sub", "aud", "exp", "iat", "auth_time", "nonce", "at_hash"),
                *(name for name in Validator.oidc_claim_scope if name != "sub"),
            ],
            "prompt_values_supported": sorted(PROMPTS),
            # Los que valen «sí» si no se dice nada, o que alguien podría suponer.
            "request_parameter_supported": False,
            "request_uri_parameter_supported": False,
            "claims_parameter_supported": False,
        }
    )


@public
@require_safe
@issuer_required
def jwks(request: HttpRequest) -> HttpResponse:
    keys = [
        {**json.loads(key.export_public()), "kid": row.kid, "use": "sig", "alg": "RS256"}
        for row, key in signing.published()
    ]
    response = _shared({"keys": keys})
    response["Cache-Control"] = f"public, max-age={signing.MAX_AGE.total_seconds():.0f}"
    return response


def _shared(data: dict[str, Any]) -> JsonResponse:
    """Público también para el código de otros sitios."""
    response = JsonResponse(data)
    response["Access-Control-Allow-Origin"] = "*"
    return response


# Autorización


@public
@form_view
@issuer_required
def authorize(request: HttpRequest) -> HttpResponse:
    """Comprueba la petición, quién es la persona y qué permite, en ese orden.

    La petición va siempre en la dirección: el formulario de permiso se envía a ella misma, y
    cada paso la comprueba entera otra vez.
    """
    try:
        scopes, credentials = core().validate_authorization_request(request)
        prompt, max_age = _options(request, credentials)
    except FatalClientError as error:
        # El cliente o el retorno no son de fiar: no se vuelve a ninguna parte.
        return _untrusted(request, error.oauthlib_error)
    except OAuthToolkitError as error:
        return _refuse(request, error.oauthlib_error)
    except errors.OAuth2Error as error:
        return _refuse(request, error)

    client = credentials["request"].client
    refuse = {"request": credentials["request"]}
    silent = "none" in prompt
    if not request.user.is_authenticated:
        if silent:
            return _refuse(request, LoginRequired(**refuse))
        return ask_to_log_in(request, _without_login(request))
    age = time.time() - request.session.get(AUTHENTICATED_AT, 0)
    if "login" in prompt or (max_age is not None and age > max_age):
        if silent:
            return _refuse(request, LoginRequired(**refuse))
        if response := confirm(request, then=_without_login(request)):
            return response

    user = logged_in(request)
    if not can_enter(user, client.application):
        description = "The user cannot use this application."
        return _refuse(request, errors.AccessDeniedError(description, **refuse))
    if request.method == "POST" and "decision" in request.POST:
        if request.POST["decision"] != "allow":
            return _refuse(request, errors.AccessDeniedError(**refuse))
        return _accept(request, user, client, scopes, credentials, consent=True)
    if not prompt & {"consent", "select_account"} and services.has_consent(user, client, scopes):
        return _accept(request, user, client, scopes, credentials)
    if silent:
        return _refuse(request, ConsentRequired(**refuse))
    context = {
        "client": client,
        "application": client.application,
        "descriptions": [text for scope, text in SCOPES.items() if scope in scopes],
        "destination": urlsplit(credentials["redirect_uri"]).netloc,
    }
    return render(request, "oidc/consent.html", context)


# Tras entrar puede acabar en la aplicación (``core.http.after_form``).
authorize.leaves_site = True  # type: ignore[attr-defined]


def _options(request: HttpRequest, credentials: dict[str, Any]) -> tuple[set[str], int | None]:
    """Lo que oauthlib no mira. Lo que no se admite se rechaza: ignorarlo engañaría."""
    asked = credentials["request"]
    # Al faltar el método, oauthlib supone ``plain``.
    if credentials.get("code_challenge_method") != "S256":
        raise errors.InvalidRequestError("code_challenge_method must be S256.", request=asked)
    if not re.fullmatch(r"[A-Za-z0-9_-]{43}", credentials.get("code_challenge") or ""):
        raise errors.InvalidRequestError("code_challenge is not valid.", request=asked)
    nonce = request.GET.get("nonce", "")
    if len(nonce) > NONCE_LENGTH or not nonce.isprintable():
        raise errors.InvalidRequestError("nonce is not valid.", request=asked)
    for name in ("request", "request_uri"):
        if name in request.GET:
            raise errors.CustomOAuth2Error(f"{name}_not_supported", request=asked)
    if request.GET.get("response_mode", "query") != "query":
        raise errors.InvalidRequestError("response_mode must be query.", request=asked)
    if "resource" in request.GET:
        raise target_error(request=asked)
    prompt = set(request.GET.get("prompt", "").split())
    if not prompt <= PROMPTS:
        raise errors.InvalidRequestError("Unknown prompt value.", request=asked)
    max_age = request.GET.get("max_age")
    if max_age is None:
        return prompt, None
    if not (max_age.isascii() and max_age.isdigit() and len(max_age) < 10):
        raise errors.InvalidRequestError("max_age is not valid.", request=asked)
    return prompt, int(max_age)


def _without_login(request: HttpRequest) -> str:
    """La misma petición, para después de entrar: ya no hay que volver a pedirlo.

    La aplicación lo comprueba con ``auth_time``, que siempre va en el ID Token.
    """
    query = QueryDict(request.META.get("QUERY_STRING", ""), mutable=True)
    prompt = [value for value in query.get("prompt", "").split() if value != "login"]
    query.pop("max_age", None)
    query.pop("prompt", None)
    if prompt:
        query["prompt"] = " ".join(prompt)
    return f"{request.path}?{query.urlencode()}"


def _accept(
    request: HttpRequest,
    user: User,
    client: Client,
    scopes: list[str],
    credentials: dict[str, Any],
    *,
    consent: bool = False,
) -> HttpResponse:
    # Lo demás lo vuelve a leer de la dirección.
    kept = {
        "redirect_uri": credentials["redirect_uri"],
        "auth_time": datetime.fromtimestamp(request.session.get(AUTHENTICATED_AT, 0), UTC),
    }
    try:
        with transaction.atomic():
            if consent:
                services.give_consent(user, client, scopes)
            uri, *_ = core().create_authorization_response(request, scopes, kept, allow=True)
            services.record_entry(user, client)
    except OAuthToolkitError as error:
        return _refuse(request, error.oauthlib_error)
    return _go(request, uri)


def _refuse(request: HttpRequest, error: errors.OAuth2Error) -> HttpResponse:
    """Vuelve al retorno, ya comprobado, con el error y quién lo emite (RFC 9207)."""
    if not error.redirect_uri:
        return _untrusted(request, error)
    answer = [*error.twotuples, ("iss", public_url())]
    return _go(request, add_params_to_uri(error.redirect_uri, answer))


def _go(request: HttpRequest, uri: str) -> HttpResponse:
    return leave(request, uri) if request.method == "POST" else HttpResponseRedirect(uri)


def _untrusted(request: HttpRequest, error: errors.OAuth2Error) -> HttpResponse:
    context = {
        "title": "No se puede continuar",
        "text": "La aplicación ha enviado una petición que no es válida. Avisa a quien la "
        f"administra e indícale este código: {error.error}.",
    }
    return render(request, "core/message.html", context, status=400)


# Entre servidores


@public
@csrf_exempt
@require_POST
@issuer_required
def token(request: HttpRequest) -> HttpResponse:
    code = request.POST.get("code", "")
    with transaction.atomic():
        # Dos canjes a la vez del mismo código: el segundo espera y ya no lo encuentra.
        AuthorizationCode.objects.select_for_update().filter(code=code).first()
        _, headers, body, status = core().create_token_response(request)
    return _answer(headers, body, status)


@public
@csrf_exempt
@form_view
@issuer_required
def userinfo(request: HttpRequest) -> HttpResponse:
    if "access_token" in request.GET:
        # Las direcciones se guardan en historiales y registros (RFC 9700).
        return JsonResponse({"error": "invalid_request"}, status=400)
    _, headers, body, status = core().create_userinfo_response(request)
    return _answer(headers, body, status)


def _answer(headers: dict[str, str], body: str, status: int) -> HttpResponse:
    """Los errores que surgen al guardar salen de DOT sin decir que son JSON."""
    response = HttpResponse(body, status=status, headers=headers)
    response["Content-Type"] = "application/json"
    response["Cache-Control"] = "no-store"
    return response
