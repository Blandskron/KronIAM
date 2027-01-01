from django.http import HttpRequest, HttpResponse
from django.shortcuts import redirect, render
from django.views.decorators.http import require_safe

from accounts.models import User
from authorization import organizations
from authorization.access import permission_required
from authorization.catalog import Permission
from authorization.services import is_allowed
from console import system
from console.admin import site
from core.access import public
from installation.services import Status, public_url, status
from installation.system import notices

# Fuera de la imagen: la portada solo enlaza.
GUIDES = "https://github.com/Blandskron/KronIAM/blob/main/docs/guias"


@public
@require_safe
def root(request: HttpRequest) -> HttpResponse:
    """La portada o, para quien ya entró, su sitio."""
    if not request.user.is_authenticated:
        issuer = public_url()
        context = {
            "installed": status() is Status.INITIALIZED,
            "issuer": issuer,
            "discovery": f"{issuer}/.well-known/openid-configuration" if issuer else None,
            "guides": GUIDES,
        }
        return render(request, "console/welcome.html", context)
    if is_allowed(request.user, Permission.SYSTEM_READ):
        return redirect("console")
    # Quien solo administra organizaciones empieza por ellas.
    if isinstance(request.user, User) and organizations.visible(request.user).exists():
        return redirect("organizations")
    return redirect("account")


@permission_required(Permission.SYSTEM_READ)
@require_safe
def home(request: HttpRequest) -> HttpResponse:
    return render(request, "console/home.html", {"notices": notices()})


@permission_required(Permission.SYSTEM_READ)
@require_safe
def system_page(request: HttpRequest) -> HttpResponse:
    context = {"facts": system.facts(), "django_admin": site.has_permission(request)}
    return render(request, "console/system.html", context)
