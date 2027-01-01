from urllib.parse import urlencode, urlsplit, urlunsplit
from uuid import UUID

from django.contrib import messages
from django.db import IntegrityError
from django.http import Http404, HttpRequest, HttpResponse, HttpResponseRedirect
from django.shortcuts import redirect, render
from django.views.decorators.http import require_POST, require_safe

from accounts.attempts import AccessError, TooManyLoginsError, logged_in
from accounts.confirmation import recent_password_required
from accounts.models import User
from accounts.reach import provider_name
from accounts.views import entered
from audit.services import Actor
from authorization.catalog import Permission
from authorization.services import is_allowed
from capabilities import services as capabilities
from capabilities.catalog import CATALOG, PROVIDERS
from capabilities.services import CapabilityError
from core.access import public, session_required
from core.http import leave, local_path
from social_access import flow, services
from social_access.flow import Flow
from social_access.providers import ProviderError

# Lo que recibe en ``error`` un front propio, además de los motivos de ``flow.FAILURES``.
EXPIRED = "expired"
OFF = "off"
CODES: dict[type[AccessError], str] = {
    services.NotLinkedError: "not_linked",
    services.AlreadyLinkedError: "already_linked",
    TooManyLoginsError: "too_many_attempts",
}


@public
@require_POST
def log_in(request: HttpRequest, provider: str) -> HttpResponse:
    target = local_path(request.POST.get("next"), "/")
    _require_in_use(provider)
    if request.user.is_authenticated:
        return redirect(target)
    return _go(request, provider, "login", target)


@session_required
@recent_password_required
@require_POST
def link(request: HttpRequest, provider: str) -> HttpResponse:
    _require_in_use(provider)
    return _go(request, provider, "link")


@session_required
@recent_password_required
@require_POST
def unlink(request: HttpRequest, provider: str) -> HttpResponse:
    if provider not in PROVIDERS:
        raise Http404
    try:
        if services.unlink(request, provider):
            messages.success(
                request, f"Ya no se puede entrar en tu cuenta con {provider_name(provider)}."
            )
    except AccessError as error:
        messages.error(request, str(error))
    return redirect("account")


@public
@require_safe
def callback(request: HttpRequest, provider: str) -> HttpResponse:
    """La vuelta. Solo sigue lo que empezó este mismo navegador y esta persona."""
    if provider not in PROVIDERS:
        raise Http404
    found = flow.returned(request, provider)
    front = found.front if found else ""
    own = str(request.user.pk) if isinstance(request.user, User) else ""
    if found is None or found.user != own:
        text = "La petición ha caducado o empezó en otro navegador."
        return _failed(request, provider, text, EXPIRED, front)
    if found.purpose == "trial":
        return _finish_trial(request, found)
    current = capabilities.current(provider)
    if current is None:
        return _failed(request, provider, "Ya no está activo.", OFF, front)
    try:
        identity = flow.identify(request, found, current[1])
        if found.purpose == "link":
            services.link(request, provider, identity)
        else:
            services.log_in(request, provider, identity)
    except ProviderError as error:
        return _failed(request, provider, flow.FAILURES[error.reason], error.reason, front)
    except TooManyLoginsError as error:
        code = CODES[type(error)]
        return _failed(request, provider, str(error), code, front, error.retry_after)
    except (AccessError, IntegrityError) as error:
        # Dos vueltas a la vez: la base solo admite una.
        known = error if isinstance(error, AccessError) else services.AlreadyLinkedError()
        return _failed(request, provider, str(known), CODES[type(known)], front)
    if front:
        # Pregunta a la API cómo ha quedado: puede faltar el segundo factor.
        return _back(front)
    if found.purpose == "link":
        messages.success(request, f"Ya puedes entrar con {provider_name(provider)}.")
        return redirect("account")
    return entered(request, found.target)


def _finish_trial(request: HttpRequest, found: Flow) -> HttpResponse:
    """Solo comprueba los datos guardados: ni crea, ni vincula, ni entra."""
    user, capability = logged_in(request), CATALOG[found.provider]
    if not is_allowed(user, Permission.SYSTEM_MANAGE):
        text = "Ya no puedes hacer esta prueba."
        return _failed(request, found.provider, text, OFF, found.front)
    revision = UUID(found.target)
    reason, identity = "", None
    try:
        values = capabilities.trial_values(capability, revision)
        try:
            identity = flow.identify(request, found, values)
        except ProviderError as error:
            reason = error.reason
        capabilities.finish_trial(capability, revision, reason, Actor.user(user.pk))
    except CapabilityError as error:
        if found.front:
            return _back(found.front, EXPIRED)
        messages.error(request, str(error))
        return redirect("capability", found.provider)
    if found.front:
        return _back(found.front, reason)
    if identity is None:
        messages.error(request, f"La prueba falla: {flow.FAILURES[reason]}")
    else:
        who = identity.label or "una cuenta sin correo"
        verified = "" if identity.trusted else ", sin garantía sobre su correo"
        messages.success(
            request,
            f"Funciona. Responde {identity.issuer} por {who}{verified}. "
            "No se ha creado ni vinculado nada.",
        )
    return redirect("capability", found.provider)


def _require_in_use(provider: str) -> None:
    if provider not in PROVIDERS or not capabilities.in_use(provider):
        raise Http404


def _go(request: HttpRequest, provider: str, purpose: str, target: str = "/") -> HttpResponse:
    current = capabilities.current(provider)
    if current is None:
        return _failed(request, provider, "Ya no está activo.", OFF)
    try:
        return leave(request, flow.start(request, provider, purpose, current[1], target))
    except ProviderError as error:
        return _failed(request, provider, flow.FAILURES[error.reason], error.reason)
    except TooManyLoginsError as error:
        return _failed(request, provider, str(error), CODES[type(error)], "", error.retry_after)


def _back(front: str, error: str = "") -> HttpResponse:
    """Al front que lo pidió. ``front`` ya se comprobó: es una ruta de este sitio."""
    parts = urlsplit(front)
    query = "&".join(filter(None, [parts.query, urlencode({"error": error}) if error else ""]))
    return HttpResponseRedirect(urlunsplit(parts._replace(query=query)))


def _failed(
    request: HttpRequest,
    provider: str,
    text: str,
    code: str,
    front: str = "",
    retry_after: int = 0,
) -> HttpResponse:
    if front:
        return _back(front, code)
    context = {"title": f"No se ha podido entrar con {provider_name(provider)}", "text": text}
    status = 429 if retry_after else 400
    response = render(request, "social_access/failed.html", context, status=status)
    if retry_after:
        response["Retry-After"] = retry_after
    return response
