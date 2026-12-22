"""Clasificación de acceso de las vistas.

Toda vista lleva un decorador que comprueba el acceso y lo declara en ``access``: uno de
estos tres o ``authorization.access.permission_required``. Una sin clasificar rompe la suite.
"""

from collections.abc import Callable
from functools import wraps
from typing import Any

from django.contrib.auth.views import redirect_to_login
from django.http import HttpRequest, HttpResponse, HttpResponseBase

type View = Callable[..., HttpResponseBase]

PUBLIC = "public"
SESSION = "session"
# Un cliente API con su token de KronIAM, sin sesión. La vista comprueba qué le dio cada
# organización (``applications.services.application_may``).
APPLICATION = "application"


def declare[V: View](view: V, access: str) -> V:
    view.access = access  # type: ignore[attr-defined]
    return view


def public[V: View](view: V) -> V:
    """Responde sin sesión. La vista decide qué muestra a cada quien."""
    return declare(view, PUBLIC)


def session_required(view: View) -> View:
    """Pide entrar. Cualquier persona activa pasa."""

    @wraps(view)
    def wrapper(request: HttpRequest, *args: Any, **kwargs: Any) -> HttpResponseBase:
        if not request.user.is_authenticated:
            return ask_to_log_in(request)
        return view(request, *args, **kwargs)

    return declare(wrapper, SESSION)


def ask_to_log_in(request: HttpRequest, then: str | None = None) -> HttpResponse:
    """Lleva a la página de acceso y después a ``then``, o a lo que se pedía.

    Tras entrar no se repite un envío: se vuelve al inicio.
    """
    safe = request.method in {"GET", "HEAD"}
    return redirect_to_login(then or (request.get_full_path() if safe else "/"))


def internal[V: View](view: V) -> V:
    """Atiende también por la dirección interna (ADR-16): solo lo que va entre servidores."""
    view.internal = True  # type: ignore[attr-defined]
    return view


def via_internal(request: HttpRequest) -> bool:
    """Si llegó por la dirección interna. Lo decide ``InternalAddressMiddleware``."""
    return bool(getattr(request, "internal", False))
