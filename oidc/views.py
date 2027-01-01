"""Extremos de OAuth 2.0 y OpenID Connect. El protocolo lo resuelven oauthlib y DOT."""

import json
import re
import time
from collections.abc import Callable
from datetime import UTC, datetime
from functools import lru_cache, wraps
from typing import Any
from urllib.parse import urlsplit

from django.conf import settings
from django.contrib.auth.views import redirect_to_login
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
from django.views.decorators.csrf import csrf_exempt, csrf_protect
from django.views.decorators.http import require_POST, require_safe
from jwcrypto import jwk, jwt
from jwcrypto.common import JWException
from oauth2_provider.exceptions import FatalClientError, OAuthToolkitError
from oauth2_provider.oauth2_backends import OAuthLibCore
from oauthlib.common import Request, add_params_to_uri
from oauthlib.oauth2.rfc6749 import errors
from oauthlib.openid.connect.core.exceptions import ConsentRequired, LoginRequired

from accounts.confirmation import confirm
from accounts.middleware import ask_for_second_factor, lacks_second_factor
from accounts.models import User
from accounts.services import log_out, logged_in
from accounts.sessions import AUTHENTICATED_AT, methods
from accounts.views import form_view
from applications.models import Client
from applications.services import access_organizations
from authorization import policies
from capabilities.catalog import SIGNUP
from capabilities.services import in_use
from core import entry, signing
from core.access import ask_to_log_in, internal, public, via_internal
from core.http import leave
from installation.services import public_url
from oidc import services
from oidc.models import AuthorizationCode
from oidc.settings import SCOPES
from oidc.validator import (
    ONE_FACTOR,
    TWO_FACTORS,
    Validator,
    api_audience,
    as_registered,
    audiences,
    must_ask_resource,
    target_error,
)
from organizations.models import Organization

# Lo que cabe en la base: PostgreSQL no recorta, falla.
NONCE_LENGTH = 255
PROMPTS = {"none", "login", "consent", "select_account"}
# Abre «Crear una cuenta» (Initiating User Registration via OpenID Connect 1.0).
CREATE = "create"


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


@internal
@public
@require_safe
@issuer_required
def metadata(request: HttpRequest) -> HttpResponse:
    """OpenID Connect Discovery y RFC 8414, que comparten nombres: un solo contenido."""
    issuer = public_url() or ""
    # Por la dirección interna, los extremos entre servidores se anuncian con ella (ADR-16).
    servers = (via_internal(request) and settings.KRONIAM.internal_url) or issuer
    browser = {"authorization_endpoint": "oidc-authorize", "end_session_endpoint": "oidc-logout"}
    names = {
        "token_endpoint": "oidc-token",
        "userinfo_endpoint": "oidc-userinfo",
        "jwks_uri": "oidc-jwks",
        "revocation_endpoint": "oidc-revoke",
        "introspection_endpoint": "oidc-introspect",
    }
    secret = ["client_secret_basic", "client_secret_post"]
    return _shared(
        {
            "issuer": issuer,
            **{name: issuer + reverse(view) for name, view in browser.items()},
            **{name: servers + reverse(view) for name, view in names.items()},
            "response_types_supported": ["code"],
            "response_modes_supported": ["query"],
            "grant_types_supported": [
                *("authorization_code", "refresh_token", "client_credentials"),
            ],
            "code_challenge_methods_supported": ["S256"],
            "token_endpoint_auth_methods_supported": [
                "client_secret_basic",
                "client_secret_post",
                "none",
            ],
            "revocation_endpoint_auth_methods_supported": [*secret, "none"],
            "introspection_endpoint_auth_methods_supported": secret,
            "authorization_response_iss_parameter_supported": True,
            "subject_types_supported": ["public"],
            "id_token_signing_alg_values_supported": ["RS256"],
            "scopes_supported": list(SCOPES),
            "claims_supported": [
                *("iss", "sub", "aud", "exp", "iat", "auth_time", "nonce", "at_hash"),
                *("amr", "acr"),
                *(name for name in Validator.oidc_claim_scope if name != "sub"),
                "permissions",
            ],
            "prompt_values_supported": sorted(_prompts()),
            "acr_values_supported": [ONE_FACTOR, TWO_FACTORS],
            # Los que valen «sí» si no se dice nada, o que alguien podría suponer.
            "request_parameter_supported": False,
            "request_uri_parameter_supported": False,
            "claims_parameter_supported": False,
        }
    )


@internal
@public
@require_safe
@issuer_required
def api_metadata(request: HttpRequest) -> HttpResponse:
    """RFC 9728: quién emite los tokens que acepta la API de KronIAM."""
    return _shared(
        {
            "resource": api_audience(),
            "resource_name": "KronIAM",
            "authorization_servers": [public_url()],
            "bearer_methods_supported": ["header"],
            "resource_documentation": f"{public_url()}{reverse('api-docs')}",
        }
    )


@internal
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
@csrf_exempt
@form_view
@issuer_required
def authorize(request: HttpRequest) -> HttpResponse:
    """Recibe la petición en la dirección o, como permite OpenID Connect, en un POST.

    Un POST sin nada en la dirección es la petición de una aplicación: pasa a la dirección
    con un 303 y sigue como GET, sin cambiar nada. El formulario de permiso se envía a la
    dirección con la petición, y ese conserva la protección CSRF.
    """
    return _from_application(request) or _authorize(request)


def _from_application(request: HttpRequest) -> HttpResponse | None:
    """Pasa a la dirección lo que una aplicación envía por POST; ``None`` si no es el caso."""
    if request.method != "POST" or request.GET:
        return None
    response = HttpResponseRedirect(f"{request.path}?{request.POST.urlencode()}")
    response.status_code = 303
    return response


@csrf_protect
def _authorize(request: HttpRequest) -> HttpResponse:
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
        return _to_sign_up(request) if CREATE in prompt else _to_log_in(request)
    if lacks_second_factor(request):
        if silent:
            return _refuse(request, LoginRequired(**refuse))
        return ask_for_second_factor(request, request.get_full_path())
    age = time.time() - request.session.get(AUTHENTICATED_AT, 0)
    if "login" in prompt or (max_age is not None and age > max_age):
        if silent:
            return _refuse(request, LoginRequired(**refuse))
        if response := _log_in_again(request):
            return response

    user = logged_in(request)
    choices = list(access_organizations(user, client.application)) if user.is_active else []
    if not choices:
        description = "The user cannot use this application."
        return _refuse(request, errors.AccessDeniedError(description, **refuse))
    if request.method == "POST" and "decision" in request.POST:
        if request.POST["decision"] != "allow":
            return _refuse(request, errors.AccessDeniedError(**refuse))
        if chosen := _chosen(request, choices):
            return _accept(request, user, client, scopes, credentials, chosen, consent=True)
    remembered = services.last_organization(user, client, choices)
    if len(choices) == 1:
        remembered = choices[0]
    # Quien quería otra cuenta y ya tenía una sesión ve con cuál va a entrar (ADR-28).
    if remembered and not prompt & {"consent", "select_account", CREATE}:
        if services.has_consent(user, client, scopes):
            return _accept(request, user, client, scopes, credentials, remembered)
        if services.skips_consent(client, credentials["redirect_uri"]):
            # Queda anotado como los demás: la persona lo ve en su cuenta y puede retirarlo.
            return _accept(request, user, client, scopes, credentials, remembered, consent=True)
    if silent:
        return _refuse(request, ConsentRequired(**refuse))
    context = {
        "client": client,
        "application": client.application,
        "descriptions": [text for scope, text in SCOPES.items() if scope in scopes],
        "destination": urlsplit(credentials["redirect_uri"]).netloc,
        # Solo se pregunta si hay varias; la recordada va marcada.
        "choices": choices if len(choices) > 1 else [],
        "remembered": remembered or choices[0],
        "allow": "Continuar" if client.application.first_party else "Permitir",
    }
    response = render(request, "oidc/consent.html", context)
    if CREATE in prompt:
        # Si no es la cuenta que quería, sale desde aquí y no pierde el camino.
        entry.remember(response, _without_login(request))
    return response


def _to_log_in(request: HttpRequest) -> HttpResponse:
    path = _without_login(request)
    return entry.remember(ask_to_log_in(request, path), path)


def _to_sign_up(request: HttpRequest) -> HttpResponse:
    """A crear la cuenta. La petición espera sin ``create``: al volver sigue como cualquiera."""
    path = _without_login(request)
    return entry.remember(redirect_to_login(path, reverse("signup")), path)


def _log_in_again(request: HttpRequest) -> HttpResponse | None:
    """Pide otra vez la contraseña, o ``None`` si llega bien y se puede continuar."""
    if not logged_in(request).has_usable_password():
        # No hay contraseña que confirmar: entra otra vez con su proveedor.
        log_out(request)
        return _to_log_in(request)
    return confirm(request, then=_without_login(request))


def _ask_what_is_missing(
    request: HttpRequest, organization: Organization, asked: Any
) -> HttpResponse | None:
    """Lo que la organización exige y esta sesión no cumple, o ``None`` si nada (T5-05)."""
    no_factor = policies.lacks_second_factor(request, organization)
    if not no_factor and not policies.login_expired(request, organization):
        return None
    if "none" in request.GET.get("prompt", "").split():
        return _refuse(request, LoginRequired(request=asked))
    if no_factor:
        return ask_for_second_factor(request, request.get_full_path())
    return _log_in_again(request)


def _chosen(request: HttpRequest, choices: list[Organization]) -> Organization | None:
    """La elegida en el formulario, solo entre las que sirven; con una sola, esa."""
    if len(choices) == 1:
        return choices[0]
    value = request.POST.get("organization", "")
    return next((o for o in choices if str(o.pk) == value), None)


# Tras entrar puede acabar en la aplicación (``core.http.after_form``).
authorize.leaves_site = True  # type: ignore[attr-defined]


def _prompts() -> set[str]:
    """Los que se admiten ahora: ``create``, solo con el registro abierto en uso."""
    return PROMPTS | {CREATE} if in_use(SIGNUP) else PROMPTS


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
    wanted = as_registered(request.GET.getlist("resource"), asked.client)
    if wanted and wanted != sorted(audiences(asked.client)):
        raise target_error(request=asked)
    if not wanted and must_ask_resource(asked.client):
        raise target_error("resource is required.", request=asked)
    prompt = set(request.GET.get("prompt", "").split())
    if not prompt <= (_prompts() if CREATE in prompt else PROMPTS):
        raise errors.InvalidRequestError("Unknown prompt value.", request=asked)
    if CREATE in prompt and len(prompt) > 1:
        raise errors.InvalidRequestError("prompt=create goes alone.", request=asked)
    max_age = request.GET.get("max_age")
    if max_age is None:
        return prompt, None
    if not (max_age.isascii() and max_age.isdigit() and len(max_age) < 10):
        raise errors.InvalidRequestError("max_age is not valid.", request=asked)
    return prompt, int(max_age)


def _without_login(request: HttpRequest) -> str:
    """La misma petición, para después de entrar o de crear la cuenta: ya no hay que pedirlo.

    La aplicación lo comprueba con ``auth_time``, que siempre va en el ID Token.
    """
    query = QueryDict(request.META.get("QUERY_STRING", ""), mutable=True)
    prompt = [value for value in query.get("prompt", "").split() if value not in {"login", CREATE}]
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
    organization: Organization,
    *,
    consent: bool = False,
) -> HttpResponse:
    if response := _ask_what_is_missing(request, organization, credentials["request"]):
        return response
    # Lo demás lo vuelve a leer de la dirección.
    kept = {
        "redirect_uri": credentials["redirect_uri"],
        "auth_time": datetime.fromtimestamp(request.session.get(AUTHENTICATED_AT, 0), UTC),
        "amr": methods(request.session),
        "resource": as_registered(request.GET.getlist("resource"), client),
        "organization": organization,
    }
    try:
        with transaction.atomic():
            if consent:
                services.give_consent(user, client, scopes, organization)
            uri, *_ = core().create_authorization_response(request, scopes, kept, allow=True)
            services.record_entry(user, client, organization)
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
    response = leave(request, uri) if request.method == "POST" else HttpResponseRedirect(uri)
    return entry.forget(request, response)


def _untrusted(request: HttpRequest, error: errors.OAuth2Error) -> HttpResponse:
    context = {
        "title": "No se puede continuar",
        "text": "La aplicación ha enviado una petición que no es válida. Avisa a quien la "
        f"administra e indícale este código: {error.error}.",
    }
    return render(request, "core/message.html", context, status=400)


# Entre servidores


@internal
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
    return _shared_with_browser(request, _answer(headers, body, status))


@internal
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


@internal
@public
@csrf_exempt
@require_POST
@issuer_required
def revoke(request: HttpRequest) -> HttpResponse:
    """RFC 7009. Un token ajeno o desconocido también responde 200."""
    _, headers, body, status = core().create_revocation_response(request)
    return _shared_with_browser(request, _answer(headers, body, status))


@internal
@public
@csrf_exempt
@require_POST
@issuer_required
def introspect(request: HttpRequest) -> HttpResponse:
    """RFC 7662, solo para un cliente con secreto de la aplicación a la que va el token."""
    caller = _caller(request)
    if caller is None:
        body = json.dumps({"error": "invalid_client"})
        return _answer({"WWW-Authenticate": 'Basic realm="KronIAM"'}, body, 401)
    answer = services.introspect(request.POST.get("token", ""), caller)
    return _answer({}, json.dumps(answer), 200)


def _caller(request: HttpRequest) -> Client | None:
    asked = Request(*core()._extract_params(request))
    validator = core().server.request_validator
    if not validator.authenticate_client(asked) or asked.client.is_usable(None) is False:
        return None
    client: Client = asked.client
    # Un servicio o un agente llama a la API; no le toca saber de los demás.
    return client if client.kind in (Client.Kind.WEB, Client.Kind.API) else None


def _shared_with_browser(request: HttpRequest, response: HttpResponse) -> HttpResponse:
    """CORS para un frontend, solo desde el origen de uno de sus retornos.

    Sin credenciales: la página no manda la cookie de KronIAM, solo el código y su verificador.
    Las peticiones son de formulario, así que el navegador no pregunta antes (OPTIONS).
    """
    response["Vary"] = "Origin"
    origin = request.headers.get("Origin")
    client_id = request.POST.get("client_id", "")
    if not origin or not client_id or "\0" in client_id:
        return response
    client = Client.objects.filter(client_id=client_id, kind=Client.Kind.FRONTEND).first()
    if client is not None and origin in client.origins():
        response["Access-Control-Allow-Origin"] = origin
    return response


def _answer(headers: dict[str, str], body: str, status: int) -> HttpResponse:
    """Los errores que surgen al guardar salen de DOT sin decir que son JSON."""
    response = HttpResponse(body, status=status, headers=headers)
    if body:
        response["Content-Type"] = "application/json"
    response["Cache-Control"] = "no-store"
    return response


# Salida


@public
@csrf_exempt
@form_view
@issuer_required
def end_session(request: HttpRequest) -> HttpResponse:
    """La petición de salida, por GET o por POST como pide OpenID Connect.

    La de la aplicación por POST pasa a la dirección, igual que en ``authorize``. La respuesta
    de la persona lleva ``decision`` y conserva la protección CSRF.
    """
    if "decision" not in request.POST and (moved := _from_application(request)):
        return moved
    return _end_session(request)


@csrf_protect
def _end_session(request: HttpRequest) -> HttpResponse:
    """OpenID Connect RP-Initiated Logout. Pregunta antes de cerrar la sesión.

    Sin preguntar, cualquier página podría sacar a la persona con un enlace. No pregunta una
    aplicación propia que trae el ID Token de esa misma persona. Solo se vuelve
    a un retorno registrado en el cliente; si no hay ninguno válido, no se sale del sitio.
    """
    try:
        client, back, person = _logout_target(request.GET)
    except ValueError as error:
        return _untrusted(request, errors.InvalidRequestError(str(error)))
    if back and (state := request.GET.get("state")):
        back = add_params_to_uri(back, [("state", state)])
    if not request.user.is_authenticated:
        return _go(request, back) if back else _logged_out(request)
    if request.method == "POST" and "decision" in request.POST:
        if request.POST["decision"] == "logout":
            log_out(request)
        if back:
            return leave(request, back)
        return _logged_out(request) if request.POST["decision"] == "logout" else _stayed(request)
    own = client is not None and client.application.first_party
    if own and person == str(logged_in(request).pk):
        log_out(request)
        return _go(request, back) if back else _logged_out(request)
    context: dict[str, Any] = {"application": client.application if client else None}
    if client is not None and own:
        context["application_name"] = client.application.name
    return render(request, "oidc/logout.html", context)


end_session.leaves_site = True  # type: ignore[attr-defined]


def _logout_target(params: QueryDict) -> tuple[Client | None, str | None, str | None]:
    """El cliente que lo pide, adónde volver y la persona del ID Token, comprobados."""
    client_id = params.get("client_id")
    # Una pista que no se puede comprobar, por ejemplo firmada con una clave ya retirada, se
    # ignora: sin ella solo se vuelve si la aplicación se identifica.
    audience, person = _hinted(params.get("id_token_hint", ""))
    if audience is not None:
        if client_id and client_id != audience:
            raise ValueError("client_id does not match id_token_hint.")
        client_id = audience
    client = None
    if client_id:
        client = None if "\0" in client_id else Client.objects.filter(client_id=client_id).first()
        if client is None or not client.is_usable(None):
            raise ValueError("Unknown client.")
    back = params.get("post_logout_redirect_uri")
    if back and not (client and client.post_logout_redirect_uri_allowed(back)):
        raise ValueError("post_logout_redirect_uri is not registered.")
    return client, back, person


def _hinted(hint: str) -> tuple[str | None, str | None]:
    """El cliente y la persona de un ID Token emitido aquí, aunque haya caducado."""
    if not hint:
        return None, None
    keys = jwk.JWKSet()
    for row, key in signing.published():
        keys.add(jwk.JWK(**{**key.export_public(as_dict=True), "kid": row.kid}))
    try:
        token = jwt.JWT(jwt=hint, key=keys, algs=["RS256"], check_claims=False)
        claims = json.loads(token.claims)
    except JWException, ValueError, TypeError:
        return None, None
    audience = claims.get("aud")
    if isinstance(audience, list) and len(audience) == 1:
        audience = audience[0]
    if claims.get("iss") != public_url() or not isinstance(audience, str):
        return None, None
    person = claims.get("sub")
    return audience, person if isinstance(person, str) else None


def _logged_out(request: HttpRequest) -> HttpResponse:
    context = {"title": "Has salido", "text": "Ya no tienes la sesión abierta."}
    return render(request, "core/message.html", context)


def _stayed(request: HttpRequest) -> HttpResponse:
    context = {"title": "Sigues dentro", "text": "Tu sesión sigue abierta."}
    return render(request, "core/message.html", context)
