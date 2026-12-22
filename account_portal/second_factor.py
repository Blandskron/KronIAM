"""Activar, renovar y retirar el segundo factor propio."""

from django import forms
from django.contrib import messages
from django.http import HttpRequest, HttpResponse
from django.shortcuts import redirect, render
from django.views.decorators.http import require_POST

from accounts import second_factor, services
from accounts.confirmation import recent_login_to_open, recent_password_required
from accounts.forms import CodeForm
from accounts.middleware import allowed_without_second_factor
from accounts.second_factor import WrongCodeError
from accounts.services import TooManyLoginsError
from accounts.views import form_view
from capabilities import catalog
from capabilities.services import in_use
from core.access import session_required
from core.http import local_path


class EnrollForm(CodeForm):
    next = forms.CharField(widget=forms.HiddenInput, required=False)


@allowed_without_second_factor
@session_required
@recent_login_to_open
@form_view
def setup(request: HttpRequest) -> HttpResponse:
    if second_factor.enabled(services.logged_in(request)):
        return redirect("account")
    target = local_path(request.POST.get("next") or request.GET.get("next"), "/account/")
    form = EnrollForm(request.POST or None, initial={"next": target})
    status, retry_after = 200, 0
    if form.is_valid():
        try:
            codes = second_factor.enroll(request, form.cleaned_data["code"])
        except WrongCodeError:
            form.add_error(
                "code", "No coincide. Comprueba la hora del teléfono y usa el siguiente."
            )
        except TooManyLoginsError as error:
            form.add_error(None, str(error))
            status, retry_after = 429, error.retry_after
        else:
            return _show_codes(request, codes, target)
    secret, image = second_factor.begin(request)
    context = {
        "form": form,
        "secret": secret,
        "image": image,
        "required": in_use(catalog.SECOND_FACTOR),
    }
    response = render(request, "account_portal/second_factor.html", context, status=status)
    if retry_after:
        response["Retry-After"] = retry_after
    return response


@session_required
@recent_password_required
@require_POST
def renew(request: HttpRequest) -> HttpResponse:
    codes = second_factor.renew_codes(request)
    return _show_codes(request, codes, "/account/") if codes else redirect("account")


@session_required
@recent_password_required
@require_POST
def disable(request: HttpRequest) -> HttpResponse:
    second_factor.disable(request)
    messages.success(request, "Segundo factor retirado.")
    return redirect("account")


def _show_codes(request: HttpRequest, codes: list[str], target: str) -> HttpResponse:
    """En la propia respuesta y una sola vez."""
    context = {"codes": [f"{code[:4]} {code[4:]}" for code in codes], "next": target}
    return render(request, "account_portal/recovery_codes.html", context)
