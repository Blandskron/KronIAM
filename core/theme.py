"""Tema claro u oscuro. La preferencia va en una cookie: funciona sin sesión."""

from django.conf import settings
from django.http import HttpRequest, HttpResponse, HttpResponseRedirect
from django.views.decorators.http import require_POST

from core.access import public
from core.http import local_path

THEMES = ("light", "dark")
MAX_AGE = 365 * 24 * 60 * 60


def context(request: HttpRequest) -> dict[str, str]:
    theme = request.COOKIES.get(settings.THEME_COOKIE_NAME, "")
    return {"theme": theme if theme in THEMES else ""}


@public
@require_POST
def choose(request: HttpRequest) -> HttpResponse:
    response = HttpResponseRedirect(local_path(request.POST.get("next"), "/"))
    theme = request.POST.get("theme")
    if theme in THEMES:
        response.set_cookie(
            settings.THEME_COOKIE_NAME,
            theme,
            max_age=MAX_AGE,
            secure=settings.SESSION_COOKIE_SECURE,
            httponly=True,
            samesite="Lax",
        )
    else:
        response.delete_cookie(settings.THEME_COOKIE_NAME, samesite="Lax")
    return response
