from collections.abc import Callable
from functools import wraps
from typing import Any

from django.http import Http404, HttpRequest, HttpResponseBase

from accounts.confirmation import confirm, console_is_idle
from authorization.catalog import Permission
from authorization.services import is_allowed
from core.access import View, ask_to_log_in, declare
from organizations.models import Organization

# Dice en qué organización se pide el permiso, a partir de la petición y de la ruta.
type Within = Callable[[HttpRequest, dict[str, Any]], Organization]


def permission_required(
    permission: Permission, within: Within | None = None
) -> Callable[[View], View]:
    """Exige el permiso en toda la plataforma o, con ``within``, en esa organización.

    Pide entrar a quien no lo ha hecho. A quien no lo tiene, 404: no revela que existe.
    Tras un rato sin usar la consola, pide otra vez la contraseña. La organización la deja en
    ``request.organization`` para la vista.
    """

    def decorator(view: View) -> View:
        @wraps(view)
        def wrapper(request: HttpRequest, *args: Any, **kwargs: Any) -> HttpResponseBase:
            if not request.user.is_authenticated:
                return ask_to_log_in(request)
            organization = within(request, kwargs) if within else None
            if not is_allowed(request.user, permission, organization):
                raise Http404
            request.organization = organization  # type: ignore[attr-defined]
            if console_is_idle(request) and (response := confirm(request)):
                return response
            return view(request, *args, **kwargs)

        return declare(wrapper, permission)

    return decorator
