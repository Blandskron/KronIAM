from collections.abc import Callable
from functools import wraps
from typing import Any

from django.http import Http404, HttpRequest, HttpResponseBase

from accounts.confirmation import confirm, console_is_idle
from authorization.catalog import Permission
from authorization.services import is_allowed
from core.access import View, ask_to_log_in, declare


def permission_required(permission: Permission) -> Callable[[View], View]:
    """Exige el permiso en toda la plataforma.

    Pide entrar a quien no lo ha hecho. A quien no lo tiene, 404: no revela que existe.
    Tras un rato sin usar la consola, pide otra vez la contraseña.
    """

    def decorator(view: View) -> View:
        @wraps(view)
        def wrapper(request: HttpRequest, *args: Any, **kwargs: Any) -> HttpResponseBase:
            if not request.user.is_authenticated:
                return ask_to_log_in(request)
            if not is_allowed(request.user, permission):
                raise Http404
            if console_is_idle(request) and (response := confirm(request)):
                return response
            return view(request, *args, **kwargs)

        return declare(wrapper, permission)

    return decorator
