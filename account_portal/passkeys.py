"""Crear y retirar las passkeys propias."""

from django.contrib import messages
from django.http import HttpRequest, HttpResponse
from django.shortcuts import redirect, render
from django.views.decorators.http import require_POST

from accounts.attempts import AccessError
from accounts.confirmation import recent_login_to_open, recent_password_required
from accounts.views import form_view
from capabilities.catalog import PASSKEYS
from core.access import session_required
from email_access.views import requires
from passkeys import services
from passkeys.forms import NewPasskeyForm


@session_required
@requires(PASSKEYS)
@recent_login_to_open
@form_view
def add(request: HttpRequest) -> HttpResponse:
    form = NewPasskeyForm(request.POST or None)
    errors: list[str] = []
    if form.is_valid():
        data = form.cleaned_data
        try:
            services.finish_creating(request, data["credential"], data["name"])
        except AccessError as error:
            errors = [str(error)]
        else:
            messages.success(request, "Passkey creada. Ya puedes entrar con ella.")
            return redirect("account")
    elif form.is_bound:
        errors = [str(text) for found in form.errors.values() for text in found]
    context = {
        "form": NewPasskeyForm(initial={"name": request.POST.get("name", "")[:60]}),
        "errors": errors,
        "options": services.begin_creating(request),
    }
    return render(request, "account_portal/passkey.html", context)


@session_required
@recent_password_required
@require_POST
def remove(request: HttpRequest, passkey: int) -> HttpResponse:
    try:
        if services.remove(request, passkey):
            messages.success(request, "Passkey retirada.")
    except AccessError as error:
        messages.error(request, str(error))
    return redirect("account")
