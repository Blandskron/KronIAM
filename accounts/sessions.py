"""Registro de sesiones: se anota al entrar y se borra al cerrar."""

import time
from datetime import timedelta
from ipaddress import ip_address
from typing import Any

from django.conf import settings
from django.contrib.sessions.backends.base import SessionBase
from django.contrib.sessions.models import Session
from django.db.models import DateTimeField, DurationField, ExpressionWrapper, F, QuerySet, Value
from django.http import HttpRequest
from django.utils import timezone

from accounts.models import User, UserSession

# Hora de la última vez que demostró quién es, dentro de la propia sesión.
AUTHENTICATED_AT = "authenticated_at"
# Se entró sin escribir la contraseña: lo sensible la pide igualmente.
WITHOUT_PASSWORD = "without_password"  # noqa: S105
# Además se dio un segundo factor.
SECOND_FACTOR = "second_factor"
# Se entró con una passkey, que vale por los dos factores. También es su nombre en la auditoría.
PASSKEY = "passkey"

# El orden importa: Edge y Opera también dicen ser Chrome, y todos, Safari.
BROWSERS = {
    "Edg": "Edge",
    "OPR/": "Opera",
    "Firefox/": "Firefox",
    "FxiOS/": "Firefox",
    "Chrome/": "Chrome",
    "CriOS/": "Chrome",
    "Safari/": "Safari",
}
SYSTEMS = {
    "Windows": "Windows",
    "Android": "Android",
    "iPhone": "iPhone",
    "iPad": "iPad",
    "Mac OS X": "macOS",
    "Linux": "Linux",
}


def register(sender: Any, request: HttpRequest, user: User, **kwargs: Any) -> None:
    """Receptor de ``user_logged_in``: ninguna forma de entrar deja una sesión sin anotar."""
    session = request.session
    session[AUTHENTICATED_AT] = int(time.time())
    session.pop(WITHOUT_PASSWORD, None)
    session.pop(SECOND_FACTOR, None)
    session.pop(PASSKEY, None)
    if session.session_key is None:
        session.create()
    key = session.session_key
    if key is None:
        raise RuntimeError("La sesión no tiene clave.")
    UserSession.objects.create(
        user=user,
        session_id=key,
        address=_address(request.META.get("REMOTE_ADDR", "")),
        user_agent=request.META.get("HTTP_USER_AGENT", "")[:256],
    )


def methods(session: SessionBase) -> list[str]:
    """Cómo se entró, con los nombres de RFC 8176. Lo que no tiene nombre allí no se dice."""
    if session.get(PASSKEY):
        return ["pop", "mfa"]
    found = [] if session.get(WITHOUT_PASSWORD) else ["pwd"]
    return [*found, "otp", "mfa"] if session.get(SECOND_FACTOR) else found


def open_sessions(user: User) -> QuerySet[UserSession]:
    """Sesiones vigentes, la usada más recientemente primero, con ``last_seen_at``."""
    lifetime = Value(timedelta(seconds=settings.SESSION_COOKIE_AGE), DurationField())
    # Cada petición renueva el plazo entero, así que el plazo dice cuándo fue la última.
    seen = ExpressionWrapper(F("session__expire_date") - lifetime, DateTimeField())
    return (
        UserSession.objects.filter(user=user, session__expire_date__gt=timezone.now())
        .annotate(last_seen_at=seen)
        .order_by("-last_seen_at")
    )


def close_sessions(user: User, only: QuerySet[UserSession] | None = None) -> int:
    """Cierra todas las sesiones de la persona, o solo ``only``. Devuelve cuántas.

    Va en la transacción de quien llama. Una petición en curso no puede recuperarlas:
    Django solo actualiza la sesión si sigue existiendo.
    """
    found = UserSession.objects.filter(user=user) if only is None else only
    keys = list(found.values_list("session_id", flat=True))
    Session.objects.filter(pk__in=keys).delete()
    return len(keys)


def device(user_agent: str) -> str:
    """Nombre orientativo: el navegador puede decir lo que quiera."""
    browser = next((name for mark, name in BROWSERS.items() if mark in user_agent), "")
    system = next((name for mark, name in SYSTEMS.items() if mark in user_agent), "")
    return " en ".join(filter(None, (browser, system))) or "Dispositivo desconocido"


def _address(value: str) -> str | None:
    try:
        return str(ip_address(value))
    except ValueError:
        return None
