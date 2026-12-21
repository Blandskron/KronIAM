from urllib.parse import urlsplit

from django.http import HttpRequest, HttpResponse, HttpResponseRedirect
from django.shortcuts import render
from django.urls import Resolver404, resolve
from django.utils.http import url_has_allowed_host_and_scheme


def local_path(value: str | None, default: str) -> str:
    """``value`` si es una ruta de este sitio; si no, ``default``."""
    if value and value.startswith("/") and url_has_allowed_host_and_scheme(value, None):
        return value
    return default


def leave(request: HttpRequest, url: str) -> HttpResponse:
    """Va a ``url`` con una página, no con una redirección.

    Tras enviar un formulario, Chrome aplica ``form-action 'self'`` a toda la cadena de
    redirecciones y la cortaría al salir del sitio. ``url`` debe estar ya comprobada.
    """
    return render(request, "core/leave.html", {"url": url})


def after_form(request: HttpRequest, path: str) -> HttpResponse:
    """Sigue en una ruta de este sitio, que puede declarar con ``leaves_site`` que sale de él."""
    try:
        view = resolve(urlsplit(path).path).func
    except Resolver404:
        view = None
    return leave(request, path) if hasattr(view, "leaves_site") else HttpResponseRedirect(path)
