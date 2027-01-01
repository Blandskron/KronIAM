"""Pedir otra vez la contraseña con la sesión abierta.

La página sustituye a la pedida, en su misma dirección, y conserva lo que se enviaba: al
acertar, la operación continúa sin repetirla.
"""

import time
from datetime import timedelta
from enum import Enum, auto
from functools import wraps
from typing import Any

from django import forms
from django.http import HttpRequest, HttpResponse, HttpResponseBase
from django.shortcuts import render

from accounts import second_factor, services
from accounts.reach import passkeys
from accounts.services import AccessError, TooManyLoginsError
from accounts.sessions import AUTHENTICATED_AT, WITHOUT_PASSWORD
from capabilities.catalog import PASSKEYS, RECOVERY
from capabilities.services import in_use
from core.access import View, ask_to_log_in
from core.forms import KronForm
from core.http import after_form

CONSOLE_IDLE = timedelta(minutes=30)
RECENT = timedelta(minutes=10)

CONSOLE_SEEN_AT = "console_seen_at"
PASSWORD_FIELD = "confirm_password"  # noqa: S105
CODE_FIELD = "confirm_code"
METHOD_FIELD = "confirm_method"


class ConfirmForm(KronForm):
    """Pide también el segundo factor a quien lo tiene."""

    confirm_password = forms.CharField(
        label="Contraseña",
        strip=False,
        max_length=1024,
        widget=forms.PasswordInput(attrs={"autocomplete": "current-password", "autofocus": True}),
    )
    confirm_code = forms.CharField(
        label="Código de tu aplicación",
        max_length=20,
        widget=forms.TextInput(attrs={"autocomplete": "one-time-code", "inputmode": "numeric"}),
    )

    def __init__(self, *args: Any, second_factor: bool, **kwargs: Any) -> None:
        super().__init__(*args, **kwargs)
        if not second_factor:
            del self.fields[CODE_FIELD]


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


def recent_login_to_open(view: View) -> View:
    """Como la anterior. Quien no tiene contraseña que escribir entra otra vez."""
    with_password = recent_password_to_open(view)

    @wraps(view)
    def wrapper(request: HttpRequest, *args: Any, **kwargs: Any) -> HttpResponseBase:
        if services.logged_in(request).has_usable_password():
            return with_password(request, *args, **kwargs)
        if _age(request) > RECENT.total_seconds():
            services.log_out(request)
            return ask_to_log_in(request)
        return view(request, *args, **kwargs)

    return wrapper


class Missing(Enum):
    """Lo que falta para seguir, a quien no lo pide con una página: la API."""

    NOTHING = auto()
    # Escribirla otra vez.
    PASSWORD = auto()
    # No tiene ninguna: hay que fijarla antes.
    NEW_PASSWORD = auto()
    # Tampoco, pero basta con volver a entrar.
    LOGIN = auto()


def missing(request: HttpRequest, *, or_login: bool = False) -> Missing:
    """Lo mismo que exigen ``recent_password_required`` y, con ``or_login``,
    ``recent_login_to_open``."""
    if or_login and not services.logged_in(request).has_usable_password():
        return Missing.LOGIN if _age(request) > RECENT.total_seconds() else Missing.NOTHING
    return missing_password(request) if _is_stale(request) else Missing.NOTHING


def missing_password(request: HttpRequest) -> Missing:
    """Lo que hace falta para confirmar, sin mirar cuándo se hizo la última vez."""
    has_one = services.logged_in(request).has_usable_password()
    return Missing.PASSWORD if has_one else Missing.NEW_PASSWORD


def _is_stale(request: HttpRequest) -> bool:
    if request.session.get(WITHOUT_PASSWORD):
        return True
    return _age(request) > RECENT.total_seconds()


def _age(request: HttpRequest) -> float:
    return time.time() - float(request.session.get(AUTHENTICATED_AT, 0))


def confirm(request: HttpRequest, then: str | None = None) -> HttpResponse | None:
    """Página que pide la contraseña, o ``None`` si llega bien y el envío puede continuar.

    Si no se enviaba nada, sigue en ``then`` o vuelve a pedir la misma página.
    """
    method = request.POST.get(METHOD_FIELD, request.method)
    user = services.logged_in(request)
    if not user.has_usable_password():
        # Entró con un proveedor externo: no hay nada que escribir.
        return render(
            request,
            "accounts/no_password.html",
            {
                "recovery": in_use(RECOVERY),
                "passkeys": in_use(PASSKEYS) and passkeys(user) > 0,
            },
        )
    form = ConfirmForm(
        request.POST if PASSWORD_FIELD in request.POST else None,
        second_factor=second_factor.enabled(user),
    )
    status, retry_after = 200, 0
    if form.is_valid():
        try:
            data = form.cleaned_data
            services.confirm_password(request, data[PASSWORD_FIELD], data.get(CODE_FIELD, ""))
        except AccessError as error:
            form.add_error(None, str(error))
            if isinstance(error, TooManyLoginsError):
                status, retry_after = 429, error.retry_after
        else:
            if method == "POST":
                return None
            return after_form(request, then or request.get_full_path())
    own = {PASSWORD_FIELD, CODE_FIELD, METHOD_FIELD, "csrfmiddlewaretoken"}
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
