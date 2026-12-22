from django.http import Http404, HttpRequest, HttpResponse
from django.shortcuts import redirect, render

from accounts.services import enter
from accounts.views import form_view
from core.access import public
from installation import services
from installation.forms import SetupForm
from installation.services import InvalidCodeError, Status, TooManyAttemptsError


@public
@form_view
def setup(request: HttpRequest) -> HttpResponse:
    if services.status() is not Status.UNINITIALIZED:
        raise Http404
    # Solo es una sugerencia: la persona la confirma y no se vuelve a leer de la petición.
    suggested = f"{request.scheme}://{request.get_host()}"
    # El enlace que enseña el arranque trae el código; escribirlo a mano también vale.
    linked = request.GET.get("code", "")[:200]
    form = SetupForm(request.POST or None, initial={"public_url": suggested, "code": linked})
    status, retry_after = 200, 0
    if form.is_valid():
        try:
            user = services.initialize_with_code(
                form.cleaned_data["code"], form.owner(), form.cleaned_data["public_url"]
            )
        except InvalidCodeError as error:
            form.add_error("code", str(error))
        except TooManyAttemptsError as error:
            form.add_error("code", str(error))
            status, retry_after = 429, error.retry_after
        else:
            enter(request, user)
            return redirect("console")
    context = {"form": form, "ask_for_code": not linked or "code" in form.errors}
    response = render(request, "installation/setup.html", context, status=status)
    if retry_after:
        response["Retry-After"] = retry_after
    return response
