from collections.abc import Callable
from functools import wraps
from typing import Any

from django import forms
from django.contrib import messages
from django.http import Http404, HttpRequest, HttpResponse, HttpResponseBase, HttpResponseRedirect
from django.shortcuts import redirect, render
from django.views.decorators.http import require_POST

from accounts.forms import CodeForm, EmailField, NewPasswordForm
from accounts.models import User
from accounts.services import InvalidLinkError, TooManyLoginsError, logged_in
from accounts.views import entered, form_view
from capabilities.catalog import LOGIN_CODE, RECOVERY, SIGNUP
from capabilities.email import EMAIL
from capabilities.services import in_use
from core.access import View, public, session_required
from core.forms import KronForm
from core.http import local_path
from email_access import services
from email_access.services import InvalidCodeError

SENT = "Mira tu correo"
ASK_AGAIN = "Si no llega en unos minutos, mira el correo no deseado y vuelve a pedirlo."


FIRST_TIME = (
    "Es la primera vez que demuestras que este correo es tuyo. Fija una contraseña nueva: "
    "lo que hubiera antes para entrar en la cuenta dejará de valer."
)


class AddressForm(KronForm):
    email = EmailField(
        label="Correo",
        widget=forms.EmailInput(attrs={"autocomplete": "username", "autofocus": True}),
    )


class SignupForm(NewPasswordForm):
    display_name = forms.CharField(
        label="Nombre",
        max_length=150,
        required=False,
        widget=forms.TextInput(attrs={"autocomplete": "name"}),
    )
    field_order = ("display_name", "password", "password_again")


def requires(code: str) -> Callable[[View], View]:
    """Desactivada, la página no existe."""

    def decorate(view: View) -> View:
        @wraps(view)
        def wrapper(request: HttpRequest, *args: Any, **kwargs: Any) -> HttpResponseBase:
            if not in_use(code):
                raise Http404
            return view(request, *args, **kwargs)

        return wrapper

    return decorate


@public
@requires(RECOVERY)
@form_view
def recover(request: HttpRequest) -> HttpResponse:
    return _ask(
        request,
        title="Recuperar la contraseña",
        lead="Te enviaremos un enlace para fijar otra.",
        act=lambda email: services.request_recovery(request, email),
        done=lambda: _sent(
            request, "Si hay una cuenta con ese correo, te hemos enviado un enlace."
        ),
    )


@public
@requires(SIGNUP)
@form_view
def signup(request: HttpRequest) -> HttpResponse:
    # Llega aquí quien pulsó «Crear cuenta» en una aplicación: si ya tiene una, vuelve con ella.
    target = local_path(request.POST.get("next") or request.GET.get("next"), "")
    return _ask(
        request,
        title="Crear una cuenta",
        lead="Te enviaremos un enlace para terminar. Así sabemos que el correo es tuyo.",
        act=lambda email: services.request_signup(request, email),
        done=lambda: _sent(request, "Te hemos enviado un mensaje con el siguiente paso."),
        target=target,
    )


@public
@requires(SIGNUP)
@form_view
def finish_signup(request: HttpRequest, token: str) -> HttpResponse:
    try:
        link = services.find_signup(token)
        form = SignupForm(request.POST or None, user=User(email=link.email))
        if form.is_valid():
            data = form.cleaned_data
            services.sign_up(token, data["display_name"], data["password"])
            messages.success(request, "Cuenta creada. Ya puedes entrar.")
            return redirect("login")
    except InvalidLinkError as error:
        return _invalid(request, str(error), "Vuelve a la página de acceso y pide otro.")
    return render(request, "email_access/signup.html", {"form": form, "email": link.email})


@public
@requires(LOGIN_CODE)
@form_view
def login_code(request: HttpRequest) -> HttpResponse:
    target = local_path(request.POST.get("next") or request.GET.get("next"), "/")
    if request.user.is_authenticated:
        return HttpResponseRedirect(target)
    return _ask(
        request,
        title="Entrar con un código",
        lead="Te enviaremos un código a tu correo.",
        act=lambda email: services.request_code(request, email, target),
        done=lambda: redirect("login-code-enter"),
        target=target,
    )


@public
@requires(LOGIN_CODE)
@form_view
def enter_code(request: HttpRequest) -> HttpResponse:
    flow = services.pending_code(request)
    if request.user.is_authenticated:
        return redirect("/")
    if flow is None:
        return redirect("login-code")
    form = CodeForm(request.POST or None)
    status, retry_after = 200, 0
    if form.is_valid():
        try:
            link = services.log_in_with_code(request, flow, form.cleaned_data["code"])
        except InvalidCodeError as error:
            form.add_error("code", str(error))
        except TooManyLoginsError as error:
            form.add_error(None, "Demasiados intentos. Pide otro código.")
            status, retry_after = 429, error.retry_after
        else:
            if link:
                messages.info(request, FIRST_TIME)
                return redirect("set-password", link)
            return entered(request, flow.target)
    return _page(request, "enter_code", {"form": form, "again": ASK_AGAIN}, status, retry_after)


@session_required
@requires(EMAIL.code)
@require_POST
def send_verification(request: HttpRequest) -> HttpResponse:
    try:
        services.request_verification(request)
    except TooManyLoginsError as error:
        messages.error(request, str(error))
    else:
        messages.success(request, f"Te hemos enviado un enlace a {logged_in(request).email}.")
    return redirect("account")


@session_required
@requires(EMAIL.code)
@form_view
def verify(request: HttpRequest, token: str) -> HttpResponse:
    """Se confirma con un botón: algunos programas de correo abren solos los enlaces."""
    try:
        services.find_verification(request, token)
        if request.method == "POST":
            services.verify(request, token)
            messages.success(request, "Correo verificado.")
            return redirect("account")
    except InvalidLinkError as error:
        text = "Entra con la cuenta de ese correo y, si hace falta, pide otro."
        return _invalid(request, str(error), text)
    return render(request, "email_access/verify.html", {"email": logged_in(request).email})


def _ask(
    request: HttpRequest,
    *,
    title: str,
    lead: str,
    act: Callable[[str], None],
    done: Callable[[], HttpResponse],
    target: str = "",
) -> HttpResponse:
    """Pide un correo. La respuesta no depende de si hay una cuenta con él."""
    form = AddressForm(request.POST or None)
    status, retry_after = 200, 0
    if form.is_valid():
        try:
            act(form.cleaned_data["email"])
        except TooManyLoginsError as error:
            form.add_error(None, str(error))
            status, retry_after = 429, error.retry_after
        else:
            return done()
    context = {"form": form, "title": title, "lead": lead, "next": target}
    return _page(request, "ask", context, status, retry_after)


def _page(
    request: HttpRequest, name: str, context: dict[str, Any], status: int, retry_after: int
) -> HttpResponse:
    response = render(request, f"email_access/{name}.html", context, status=status)
    if retry_after:
        response["Retry-After"] = retry_after
    return response


def _sent(request: HttpRequest, text: str) -> HttpResponse:
    return render(request, "core/message.html", {"title": SENT, "text": f"{text} {ASK_AGAIN}"})


def _invalid(request: HttpRequest, title: str, text: str) -> HttpResponse:
    return render(request, "core/message.html", {"title": title, "text": text}, status=404)
