from django.contrib import messages
from django.http import HttpRequest, HttpResponse
from django.shortcuts import redirect, render

from accounts.models import User
from accounts.services import InvalidLinkError
from accounts.views import form_view
from capabilities.catalog import INVITATIONS
from core.access import public
from email_access.views import SignupForm, requires
from invitations import services
from invitations.services import OtherAccountError
from organizations.models import Invitation


@public
@requires(INVITATIONS)
@form_view
def answer(request: HttpRequest, token: str) -> HttpResponse:
    """Se acepta con un botón: algunos programas de correo abren solos los enlaces."""
    try:
        invitation = services.find(token)
        if isinstance(request.user, User):
            return _accept(request, request.user, invitation, token)
        if services.has_account(invitation):
            context = {"invitation": invitation, "path": request.path}
            return render(request, "invitations/enter.html", context)
        return _sign_up(request, invitation, token)
    except InvalidLinkError as error:
        return _message(request, str(error), "Pide otra a quien te invitó.", 404)


def _accept(request: HttpRequest, user: User, invitation: Invitation, token: str) -> HttpResponse:
    try:
        if invitation.email != user.email:
            raise OtherAccountError
        if request.method == "POST":
            organization = services.accept(user, token)
            messages.success(request, f"Ya eres miembro de {organization.name}.")
            return redirect("account")
    except OtherAccountError as error:
        text = "Sal de esta cuenta y abre otra vez el enlace con la del correo que lo recibió."
        return _message(request, str(error), text, 403)
    return render(request, "invitations/accept.html", {"invitation": invitation})


def _sign_up(request: HttpRequest, invitation: Invitation, token: str) -> HttpResponse:
    form = SignupForm(request.POST or None, user=User(email=invitation.email))
    if form.is_valid():
        data = form.cleaned_data
        organization = services.sign_up(token, data["display_name"], data["password"])
        messages.success(request, f"Cuenta creada en {organization.name}. Ya puedes entrar.")
        return redirect("login")
    return render(request, "invitations/signup.html", {"form": form, "invitation": invitation})


def _message(request: HttpRequest, title: str, text: str, status: int) -> HttpResponse:
    return render(request, "core/message.html", {"title": title, "text": text}, status=status)
