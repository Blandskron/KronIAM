from collections.abc import Callable
from functools import wraps

from django.contrib.auth.views import redirect_to_login
from django.http import Http404, HttpRequest, HttpResponse

from authorization.services import is_platform_owner

type View = Callable[[HttpRequest], HttpResponse]


def owner_required(view: View) -> View:
    """Pide entrar a quien no lo ha hecho. A quien no tiene permiso, 404."""

    @wraps(view)
    def wrapper(request: HttpRequest) -> HttpResponse:
        if not request.user.is_authenticated:
            return redirect_to_login(request.get_full_path())
        if not is_platform_owner(request.user):
            raise Http404
        return view(request)

    return wrapper
