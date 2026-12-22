import secrets
from urllib.parse import urlsplit

from django.http import HttpRequest, HttpResponse, HttpResponseRedirect
from django.shortcuts import render
from django.urls import Resolver404, resolve
from django.utils.http import url_has_allowed_host_and_scheme
from django.views.decorators.http import require_safe

from core.access import public


def local_path(value: str | None, default: str) -> str:
    """``value`` si es una ruta de este sitio; si no, ``default``."""
    if value and value.startswith("/") and url_has_allowed_host_and_scheme(value, None):
        return value
    return default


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
