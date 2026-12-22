from uuid import UUID

from django.contrib import messages
from django.db import IntegrityError
from django.http import HttpRequest, HttpResponse
from django.shortcuts import redirect, render
from django.views.decorators.http import require_POST, require_safe

from accounts.attempts import AccessError, TooManyLoginsError, logged_in
from accounts.confirmation import recent_password_required
from accounts.models import User
from accounts.views import entered
from audit.services import Actor
from authorization.catalog import Permission
from authorization.services import is_allowed
from capabilities import services as capabilities
from capabilities.catalog import CATALOG, GOOGLE
from capabilities.definitions import Values
from capabilities.services import CapabilityError
from core.access import public, session_required
from core.http import leave, local_path
from email_access.views import requires
from social_access import google, services
from social_access.google import Flow, GoogleError

FAILED = "No se ha podido entrar con Google"


@public
@requires(GOOGLE)
@require_POST
def log_in(request: HttpRequest) -> HttpResponse:
    target = local_path(request.POST.get("next"), "/")
    if request.user.is_authenticated:
        return redirect(target)
    return _go(request, "login", target)


@session_required
@requires(GOOGLE)
@recent_password_required
@require_POST
def link(request: HttpRequest) -> HttpResponse:
    return _go(request, "link")


@session_required
@recent_password_required
@require_POST
def unlink(request: HttpRequest) -> HttpResponse:
    if services.unlink(request):
        messages.success(request, "Ya no se puede entrar en tu cuenta con Google.")
    return redirect("account")


@public
@require_safe
def callback(request: HttpRequest) -> HttpResponse:
    """La vuelta de Google. Solo sigue lo que empezó este mismo navegador y esta persona."""
    flow = google.returned(request)
    own = str(request.user.pk) if isinstance(request.user, User) else ""
    if flow is None or flow.user != own:
        return _failed(request, "La petición ha caducado o empezó en otro navegador.")
    if flow.purpose == "trial":
        return _finish_trial(request, flow)
    values = _values()
    if values is None:
        return _failed(request, "Ya no está activo.")
    try:
        identity = google.identify(request, flow, values)
        if flow.purpose == "link":
            services.link(request, identity)
            messages.success(request, "Ya puedes entrar con tu cuenta de Google.")
            return redirect("account")
        services.log_in(request, identity)
    except GoogleError as error:
        return _failed(request, google.FAILURES[error.reason])
    except TooManyLoginsError as error:
        return _failed(request, str(error), error.retry_after)
    except (AccessError, IntegrityError) as error:
        text = str(error) if isinstance(error, AccessError) else services.AlreadyLinkedError.message
        return _failed(request, text)
    return entered(request, flow.target)


def _finish_trial(request: HttpRequest, flow: Flow) -> HttpResponse:
    """Solo comprueba los datos guardados: ni crea, ni vincula, ni entra."""
    user, capability = logged_in(request), CATALOG[GOOGLE]
    if not is_allowed(user, Permission.SYSTEM_MANAGE):
        return _failed(request, "Ya no puedes hacer esta prueba.")
    try:
        values = capabilities.trial_values(capability, UUID(flow.target))
        reason, identity = "", None
        try:
            identity = google.identify(request, flow, values)
        except GoogleError as error:
            reason = error.reason
        capabilities.finish_trial(capability, UUID(flow.target), reason, Actor.user(user.pk))
    except CapabilityError as error:
        messages.error(request, str(error))
        return redirect("capability", GOOGLE)
    if identity is None:
        messages.error(request, f"La prueba falla: {google.FAILURES[reason]}")
    else:
        verified = "verificado" if identity.trusted else "sin garantía de Google"
        messages.success(
            request,
            f"Funciona. Responde {identity.issuer} por {identity.email or 'una cuenta sin correo'} "
            f"({verified}). No se ha creado ni vinculado nada.",
        )
    return redirect("capability", GOOGLE)


def _go(request: HttpRequest, purpose: str, target: str = "/") -> HttpResponse:
    values = _values()
    if values is None:
        return _failed(request, "Ya no está activo.")
    try:
        return leave(request, google.start(request, purpose, values, target))
    except TooManyLoginsError as error:
        return _failed(request, str(error), error.retry_after)


def _values() -> Values | None:
    found = capabilities.current(GOOGLE)
    return found[1] if found else None


def _failed(request: HttpRequest, text: str, retry_after: int = 0) -> HttpResponse:
    context = {"title": FAILED, "text": text}
    status = 429 if retry_after else 400
    response = render(request, "social_access/failed.html", context, status=status)
    if retry_after:
        response["Retry-After"] = retry_after
    return response
