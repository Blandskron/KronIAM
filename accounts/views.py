from django.contrib import messages
from django.http import HttpRequest, HttpResponse, HttpResponseRedirect
from django.shortcuts import redirect, render
from django.views.decorators.http import require_http_methods, require_POST

from accounts import services
from accounts.forms import LoginForm, NewPasswordForm
from accounts.services import InvalidCredentialsError, InvalidLinkError, TooManyLoginsError
from capabilities.catalog import LOGIN_CODE, RECOVERY, SIGNUP
from capabilities.services import in_use
from core.access import public
from core.http import after_form, local_path

form_view = require_http_methods(["GET", "HEAD", "POST"])


@public
@form_view
def login(request: HttpRequest) -> HttpResponse:
    target = local_path(request.POST.get("next") or request.GET.get("next"), "/")
    if request.user.is_authenticated:
        return HttpResponseRedirect(target)
    form = LoginForm(request.POST or None)
    status, retry_after = 200, 0
    if form.is_valid():
        try:
            services.log_in(request, form.cleaned_data["email"], form.cleaned_data["password"])
        except InvalidCredentialsError as error:
            form.add_error(None, str(error))
        except TooManyLoginsError as error:
            form.add_error(None, str(error))
            status, retry_after = 429, error.retry_after
        else:
            return after_form(request, target)
    context = {
        "form": form,
        "next": target,
        "recovery": in_use(RECOVERY),
        "signup": in_use(SIGNUP),
        "login_code": in_use(LOGIN_CODE),
    }
    response = render(request, "accounts/login.html", context, status=status)
    if retry_after:
        response["Retry-After"] = retry_after
    return response


@public
@require_POST
def logout(request: HttpRequest) -> HttpResponse:
    services.log_out(request)
    return redirect("login")


@public
@form_view
def set_password(request: HttpRequest, token: str) -> HttpResponse:
    try:
        link = services.find_password_link(token)
        form = NewPasswordForm(request.POST or None, user=link.user)
        if form.is_valid():
            services.set_password_with_link(token, form.cleaned_data["password"])
            if request.user == link.user:
                # El cambio invalida esta sesión, y el aviso se perdería con ella.
                request.session.flush()
            messages.success(request, "Contraseña cambiada. Ya puedes entrar con ella.")
            return redirect("login")
    except InvalidLinkError as error:
        text = "Pide otro a quien administra el servidor."
        if in_use(RECOVERY):
            text = "Pide otro en la página de acceso, con «He olvidado la contraseña»."
        context = {"title": str(error), "text": text}
        return render(request, "core/message.html", context, status=404)
    return render(request, "accounts/set_password.html", {"form": form, "email": link.user.email})
