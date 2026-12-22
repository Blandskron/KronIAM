from typing import Any
from uuid import UUID

from django import forms
from django.contrib import messages
from django.http import HttpRequest, HttpResponse
from django.shortcuts import redirect, render
from django.views.decorators.http import require_POST

from accounts import second_factor, services
from accounts.forms import NewPasswordForm
from accounts.services import TooManyLoginsError, WrongPasswordError
from accounts.sessions import device, open_sessions
from accounts.views import form_view
from authorization.catalog import Permission
from authorization.services import is_allowed
from capabilities.catalog import PASSKEYS
from capabilities.email import EMAIL
from capabilities.services import in_use
from core.access import session_required
from core.forms import KronForm
from oidc.services import grants, revoke_consent
from passkeys.services import domain, owned
from social_access.services import linkable


class NameForm(KronForm):
    display_name = forms.CharField(
        label="Nombre",
        max_length=150,
        required=False,
        widget=forms.TextInput(attrs={"autocomplete": "name"}),
    )


class ChangePasswordForm(NewPasswordForm):
    current = forms.CharField(
        label="Contraseña actual",
        strip=False,
        max_length=1024,
        widget=forms.PasswordInput(attrs={"autocomplete": "current-password"}),
    )
    field_order = ("current", "password", "password_again")

    def __init__(self, *args: Any, **kwargs: Any) -> None:
        super().__init__(*args, **kwargs)
        self.fields["password"].label = "Contraseña nueva"


@session_required
@form_view
def home(request: HttpRequest) -> HttpResponse:
    user = services.logged_in(request)
    form = NameForm(request.POST or None, initial={"display_name": user.display_name})
    if form.is_valid():
        services.change_name(user, form.cleaned_data["display_name"])
        messages.success(request, "Nombre guardado.")
        return redirect("account")
    current = request.session.session_key
    sessions = [(s, device(s.user_agent), s.session_id == current) for s in open_sessions(user)]
    context = {
        "form": form,
        "sessions": sessions,
        "grants": grants(user),
        "verified": user.email_verified_at is not None,
        "can_verify": in_use(EMAIL.code),
        "second_factor": second_factor.enabled(user),
        "codes_left": second_factor.codes_left(user),
        "has_password": user.has_usable_password(),
        "providers": linkable(user),
        "passkeys": owned(user),
        "can_use_passkeys": in_use(PASSKEYS),
        "domain": domain(),
    }
    return _render(request, "home", context)


@session_required
@form_view
def password(request: HttpRequest) -> HttpResponse:
    form = ChangePasswordForm(request.POST or None, user=services.logged_in(request))
    status, retry_after = 200, 0
    if form.is_valid():
        data = form.cleaned_data
        try:
            services.change_password(request, data["current"], data["password"])
        except WrongPasswordError as error:
            form.add_error("current", str(error))
        except TooManyLoginsError as error:
            form.add_error(None, str(error))
            status, retry_after = 429, error.retry_after
        else:
            messages.success(request, "Contraseña cambiada. Se han cerrado tus otras sesiones.")
            return redirect("account")
    response = _render(request, "password", {"form": form}, status)
    if retry_after:
        response["Retry-After"] = retry_after
    return response


@session_required
@require_POST
def close_session(request: HttpRequest, session_id: UUID) -> HttpResponse:
    services.revoke_sessions(request, session_id)
    # También si ya no existía: el resultado es el mismo, y no dice si es de otra persona.
    messages.success(request, "Sesión cerrada.")
    return redirect("account")


@session_required
@require_POST
def close_other_sessions(request: HttpRequest) -> HttpResponse:
    services.revoke_sessions(request)
    messages.success(request, "Se han cerrado tus otras sesiones.")
    return redirect("account")


@session_required
@require_POST
def revoke(request: HttpRequest, consent_id: UUID) -> HttpResponse:
    revoke_consent(services.logged_in(request), consent_id)
    messages.success(request, "Permiso retirado. La aplicación volverá a pedirlo.")
    return redirect("account")


def _render(
    request: HttpRequest, page: str, context: dict[str, Any], status: int = 200
) -> HttpResponse:
    context["console"] = is_allowed(request.user, Permission.SYSTEM_READ)
    return render(request, f"account_portal/{page}.html", context, status=status)
