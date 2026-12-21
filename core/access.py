"""Clasificación de acceso de las vistas.

Toda vista lleva un decorador que comprueba el acceso y lo declara en ``access``: uno de
estos dos o ``authorization.access.permission_required``. Una sin clasificar rompe la suite.
"""

from collections.abc import Callable

from django.contrib.auth.decorators import login_required
from django.http import HttpResponseBase

type View = Callable[..., HttpResponseBase]

PUBLIC = "public"
SESSION = "session"


def declare[V: View](view: V, access: str) -> V:
    view.access = access  # type: ignore[attr-defined]
    return view


def public[V: View](view: V) -> V:
    """Responde sin sesión. La vista decide qué muestra a cada quien."""
    return declare(view, PUBLIC)


def session_required(view: View) -> View:
    """Pide entrar. Cualquier persona activa pasa."""
    return declare(login_required(view), SESSION)
