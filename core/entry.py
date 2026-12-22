"""La petición de una aplicación que trajo aquí a la persona.

Quien recupera su contraseña o crea su cuenta pierde el ``next`` por el camino. Una cookie de
una hora lo recuerda, para acabar en la aplicación y no en KronIAM. No concede nada: la
petición se comprueba entera al volver.
"""

from django.conf import settings
from django.core import signing
from django.http import HttpRequest, HttpResponse

from core.http import local_path

SALT = "core.entry"
MAX_AGE = 60 * 60
# Una cookie más larga la descartaría el navegador.
LONGEST = 3500


def remember(response: HttpResponse, path: str) -> HttpResponse:
    value = signing.dumps(path, salt=SALT, compress=True)
    if len(value) <= LONGEST:
        response.set_cookie(
            settings.ENTRY_COOKIE_NAME,
            value,
            max_age=MAX_AGE,
            secure=settings.SESSION_COOKIE_SECURE,
            httponly=True,
            samesite="Lax",
        )
    return response


def recall(request: HttpRequest) -> str:
    try:
        path = signing.loads(
            request.COOKIES.get(settings.ENTRY_COOKIE_NAME, ""), salt=SALT, max_age=MAX_AGE
        )
    except signing.BadSignature:
        return ""
    return local_path(path if isinstance(path, str) else None, "")


def forget(request: HttpRequest, response: HttpResponse) -> HttpResponse:
    """Ya llegó a la aplicación, o se le negó: no hay nada que retomar."""
    if settings.ENTRY_COOKIE_NAME in request.COOKIES:
        response.delete_cookie(settings.ENTRY_COOKIE_NAME, samesite="Lax")
    return response
