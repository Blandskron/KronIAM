from collections.abc import Callable
from functools import wraps
from typing import Any

from django.contrib.auth.views import redirect_to_login
from django.http import Http404, HttpRequest, HttpResponseBase

from authorization.catalog import Permission
from authorization.services import is_allowed
from core.access import View, declare


def permission_required(permission: Permission) -> Callable[[View], View]:
    """Exige el permiso en toda la plataforma.

    Pide entrar a quien no lo ha hecho. A quien no lo tiene, 404: no revela que existe.
    """

    def decorator(view: View) -> View:
        @wraps(view)
        def wrapper(request: HttpRequest, *args: Any, **kwargs: Any) -> HttpResponseBase:
            if not request.user.is_authenticated:
                # Tras entrar no se puede repetir un envío: se vuelve al inicio.
                safe = request.method in {"GET", "HEAD"}
                return redirect_to_login(request.get_full_path() if safe else "/")
            if not is_allowed(request.user, permission):
                raise Http404
            return view(request, *args, **kwargs)

        return declare(wrapper, permission)

    return decorator
