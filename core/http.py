import secrets
from urllib.parse import urlsplit

from django.http import HttpRequest, HttpResponse, HttpResponseRedirect, JsonResponse
from django.shortcuts import render
from django.urls import Resolver404, resolve
from django.utils.http import url_has_allowed_host_and_scheme
from django.views import defaults
from django.views.decorators.http import require_safe

from core.access import public


def local_path(value: str | None, default: str) -> str:
    """``value`` si es una ruta de este sitio; si no, ``default``."""
    if value and value.startswith("/") and url_has_allowed_host_and_scheme(value, None):
        return value
    return default


API = "/api/v1/"


def problem(code: str, detail: str, status: int) -> JsonResponse:
    """Un error de la API antes de llegar a ella, con la forma de los suyos (``api.errors``)."""
    return JsonResponse({"code": code, "detail": detail}, status=status)


def refuse(request: HttpRequest, title: str, text: str, *, status: int, code: str) -> HttpResponse:
    """Una página con el motivo o, a quien llama a la API, el mismo motivo en JSON."""
    if request.path.startswith(API):
        return problem(code, f"{title}. {text}", status)
    return render(request, "core/message.html", {"title": title, "text": text}, status=status)


# Los tres de ``config.urls``: lo que falla sin llegar a una vista, o dentro de ella.


def invalid(request: HttpRequest, exception: Exception) -> HttpResponse:
    if request.path.startswith(API):
        return problem("bad_request", "La petición no es válida. Revisa la dirección.", 400)
    return defaults.bad_request(request, exception)


def missing(request: HttpRequest, exception: Exception) -> HttpResponse:
    if request.path.startswith(API):
        return problem("not_found", "Esta ruta no existe. Las de la API terminan en «/».", 404)
    return defaults.page_not_found(request, exception)


def failed(request: HttpRequest) -> HttpResponse:
    if request.path.startswith(API):
        return problem("error", "Algo ha fallado y ha quedado registrado.", 500)
    return defaults.server_error(request)


# Destinos pendientes en la sesión, por clave. Pocos: se usan al momento.
LEAVING = "leaving"
KEPT = 5


def leave(request: HttpRequest, url: str) -> HttpResponse:
    """Va a ``url`` con una página, no con una redirección.

    Tras enviar un formulario, Chrome aplica ``form-action 'self'`` a toda la cadena de
    redirecciones y la cortaría al salir del sitio. ``url`` debe estar ya comprobada.

    La recarga automática apunta a ``/leave/<clave>/``, que redirige a ``url``: HtmlUnit,
    el navegador de la suite de conformidad, pasa a minúsculas toda la recarga, y con ella
    el ``client_id`` o el ``state``. La clave es hexadecimal y no le afecta.
    """
    key = secrets.token_hex(16)
    pending = dict(list(request.session.get(LEAVING, {}).items())[-(KEPT - 1) :])
    request.session[LEAVING] = pending | {key: url}
    return render(request, "core/leave.html", {"url": url, "step": f"/leave/{key}/"})


@public
@require_safe
def leaving(request: HttpRequest, key: str) -> HttpResponse:
    """El siguiente paso de ``leave``, una sola vez. Sin él, al inicio."""
    pending = dict(request.session.get(LEAVING, {}))
    url = pending.pop(key.lower(), None)
    request.session[LEAVING] = pending
    return HttpResponseRedirect(url or "/")


def after_form(request: HttpRequest, path: str) -> HttpResponse:
    """Sigue en una ruta de este sitio, que puede declarar con ``leaves_site`` que sale de él."""
    try:
        view = resolve(urlsplit(path).path).func
    except Resolver404:
        view = None
    return leave(request, path) if hasattr(view, "leaves_site") else HttpResponseRedirect(path)
