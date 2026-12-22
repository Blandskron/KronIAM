"""Pedir otra vez la contraseña con la sesión abierta.

La página sustituye a la pedida, en su misma dirección, y conserva lo que se enviaba: al
acertar, la operación continúa sin repetirla.
"""

import time
from datetime import timedelta
from functools import wraps
from typing import Any

from django import forms
from django.http import HttpRequest, HttpResponse, HttpResponseBase
from django.shortcuts import render

from accounts import services
from accounts.services import AccessError, TooManyLoginsError
from accounts.sessions import AUTHENTICATED_AT, WITHOUT_PASSWORD
from core.access import View
from core.forms import KronForm
from core.http import after_form

CONSOLE_IDLE = timedelta(minutes=30)
RECENT = timedelta(minutes=10)

CONSOLE_SEEN_AT = "console_seen_at"
PASSWORD_FIELD = "confirm_password"  # noqa: S105
METHOD_FIELD = "confirm_method"


class ConfirmForm(KronForm):
    confirm_password = forms.CharField(
        label="Contraseña",
        strip=False,
        max_length=1024,
        widget=forms.PasswordInput(attrs={"autocomplete": "current-password", "autofocus": True}),
    )


def console_is_idle(request: HttpRequest) -> bool:
    """Si la consola lleva demasiado sin usarse. Usar otras páginas no cuenta como uso."""
    session = request.session
    last = max(session.get(AUTHENTICATED_AT, 0), session.get(CONSOLE_SEEN_AT, 0))
    if time.time() - last > CONSOLE_IDLE.total_seconds():
        return True
    session[CONSOLE_SEEN_AT] = int(time.time())
    return False


def recent_password_required(view: View) -> View:
    """Para operaciones sensibles: al enviarlas exige haber escrito la contraseña hace poco."""

    @wraps(view)
    def wrapper(request: HttpRequest, *args: Any, **kwargs: Any) -> HttpResponseBase:
        stale = request.method == "POST" and _is_stale(request)
        if stale and (response := confirm(request)):
            return response
        return view(request, *args, **kwargs)

    return wrapper


def recent_password_to_open(view: View) -> View:
    """Como la anterior, pero también al abrir la página: para formularios con secretos, que
    no se conservan si hay que confirmar al enviarlos."""

    @wraps(view)
    def wrapper(request: HttpRequest, *args: Any, **kwargs: Any) -> HttpResponseBase:
        if _is_stale(request) and (response := confirm(request)):
            return response
        return view(request, *args, **kwargs)

    return wrapper


def _is_stale(request: HttpRequest) -> bool:
    if request.session.get(WITHOUT_PASSWORD):
        return True
    age: float = time.time() - request.session.get(AUTHENTICATED_AT, 0)
    return age > RECENT.total_seconds()


def confirm(request: HttpRequest, then: str | None = None) -> HttpResponse | None:
    """Página que pide la contraseña, o ``None`` si llega bien y el envío puede continuar.

    Si no se enviaba nada, sigue en ``then`` o vuelve a pedir la misma página.
    """
    method = request.POST.get(METHOD_FIELD, request.method)
    form = ConfirmForm(request.POST if PASSWORD_FIELD in request.POST else None)
    status, retry_after = 200, 0
    if form.is_valid():
        try:
            services.confirm_password(request, form.cleaned_data[PASSWORD_FIELD])
        except AccessError as error:
            form.add_error(None, str(error))
            if isinstance(error, TooManyLoginsError):
                status, retry_after = 429, error.retry_after
        else:
            if method == "POST":
                return None
            return after_form(request, then or request.get_full_path())
    own = {PASSWORD_FIELD, METHOD_FIELD, "csrfmiddlewaretoken"}
    pending = [
        (name, value)
        for name, values in request.POST.lists()
        if name not in own
        for value in values
    ]
    if any("password" in name for name, _ in pending):
        # Un secreto no vuelve en la página: se abre otra vez el formulario, vacío.
        method, pending = "GET", []
    context = {"form": form, "method": method, "pending": pending}
    response = render(request, "accounts/confirm.html", context, status=status)
    if retry_after:
        response["Retry-After"] = retry_after
    return response
