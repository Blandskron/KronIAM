from collections.abc import Callable
from functools import wraps
from typing import Any

from django.core.exceptions import PermissionDenied
from django.http import Http404, HttpRequest, HttpResponseBase

from accounts.confirmation import confirm, console_is_idle
from accounts.middleware import ask_for_second_factor
from accounts.models import User
from authorization import denials, policies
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
    Tras un rato sin usar la consola, pide otra vez la contraseña. Dentro de una organización
    aplica además sus políticas. Deja a la vista ``request.organization`` y
    ``request.permission``. Lo denegado queda en la auditoría.
    """

    def decorator(view: View) -> View:
        @wraps(view)
        def wrapper(request: HttpRequest, *args: Any, **kwargs: Any) -> HttpResponseBase:
            user = request.user
            if not isinstance(user, User):
                return ask_to_log_in(request)
            organization = within(request, kwargs) if within else None
            if not is_allowed(user, permission, organization):
                denials.note(user, permission, organization)
                raise Http404
            request.organization = organization  # type: ignore[attr-defined]
            request.permission = permission  # type: ignore[attr-defined]
            if organization and policies.lacks_second_factor(request, organization):
                safe = request.method in {"GET", "HEAD"}
                return ask_for_second_factor(request, request.get_full_path() if safe else "/")
            old = organization is not None and policies.login_expired(request, organization)
            if (console_is_idle(request) or old) and (response := confirm(request)):
                return response
            try:
                return view(request, *args, **kwargs)
            except PermissionDenied:
                denials.note(user, permission, organization, beyond_role=True)
                raise

        return declare(wrapper, permission)

    return decorator
