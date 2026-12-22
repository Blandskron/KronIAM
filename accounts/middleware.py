from collections.abc import Callable
from typing import Any
from urllib.parse import urlencode

from django.http import HttpRequest, HttpResponse, HttpResponseRedirect, JsonResponse
from django.urls import reverse

from accounts import second_factor, services
from accounts.models import User
from accounts.sessions import SECOND_FACTOR
from capabilities import catalog
from capabilities.services import in_use
from core.access import PUBLIC, ask_to_log_in

type View = Callable[..., Any]


def allowed_without_second_factor[V: View](view: V) -> V:
    """Lo imprescindible para configurarlo."""
    view.allowed_without_second_factor = True  # type: ignore[attr-defined]
    return view


def lacks_second_factor(request: HttpRequest) -> bool:
    """Es obligatorio y esta sesión no lo tiene. Lo pregunta también ``oidc.views.authorize``."""
    return (
        request.user.is_authenticated
        and not request.session.get(SECOND_FACTOR)
        and in_use(catalog.SECOND_FACTOR)
    )


def ask_for_second_factor(request: HttpRequest, then: str) -> HttpResponse:
    if isinstance(request.user, User) and second_factor.enabled(request.user):
        # Lo tiene y esta sesión no lo demostró: entra otra vez.
        services.log_out(request)
        return ask_to_log_in(request, then)
    query = urlencode({"next": then})
    return HttpResponseRedirect(f"{reverse('account-second-factor')}?{query}")


class SecondFactorMiddleware:
    """Si es obligatorio, una sesión sin él solo sirve para configurarlo.

    Lo mira en cada página y no solo al entrar: al activar la capacidad alcanza a las sesiones
    que ya estaban abiertas.
    """

    def __init__(self, get_response: Callable[[HttpRequest], HttpResponse]) -> None:
        self.get_response = get_response

    def __call__(self, request: HttpRequest) -> HttpResponse:
        return self.get_response(request)

    def process_view(
        self, request: HttpRequest, view: View, args: Any, kwargs: Any
    ) -> HttpResponse | None:
        if getattr(view, "access", None) == PUBLIC:
            return None
        if hasattr(view, "allowed_without_second_factor") or not lacks_second_factor(request):
            return None
        if request.path.startswith("/api/"):
            detail = "Hace falta un segundo factor. Abre tu cuenta y configúralo."
            return JsonResponse({"code": "second_factor_required", "detail": detail}, status=403)
        path = request.get_full_path() if request.method in {"GET", "HEAD"} else "/"
        return ask_for_second_factor(request, path)
