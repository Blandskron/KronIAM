from django.http import HttpRequest, HttpResponse
from django.shortcuts import redirect, render

from accounts.attempts import TooManyLoginsError
from accounts.views import entered, form_view
from capabilities.catalog import PASSKEYS
from core.access import public
from core.http import local_path
from email_access.views import requires
from passkeys import services
from passkeys.forms import AnswerForm
from passkeys.services import InvalidPasskeyError


@public
@requires(PASSKEYS)
@form_view
def log_in(request: HttpRequest) -> HttpResponse:
    target = local_path(request.POST.get("next") or request.GET.get("next"), "/")
    if request.user.is_authenticated:
        return redirect(target)
    form = AnswerForm(request.POST or None)
    status, retry_after = 200, 0
    if form.is_valid():
        try:
            services.log_in(request, form.cleaned_data["credential"])
        except InvalidPasskeyError as error:
            form.add_error(None, str(error))
        except TooManyLoginsError as error:
            form.add_error(None, str(error))
            status, retry_after = 429, error.retry_after
        else:
            return entered(request, target)
    # Cada intento lleva un reto nuevo, y la respuesta anterior no se devuelve.
    errors = [str(text) for found in form.errors.values() for text in found]
    context = {
        "form": AnswerForm(),
        "errors": errors,
        "next": target,
        "options": services.begin_entering(request),
    }
    response = render(request, "passkeys/log_in.html", context, status=status)
    if retry_after:
        response["Retry-After"] = retry_after
    return response
