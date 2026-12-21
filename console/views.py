from django.http import HttpRequest, HttpResponse
from django.shortcuts import redirect, render
from django.views.decorators.http import require_safe

from authorization.access import permission_required
from authorization.catalog import Permission
from authorization.services import is_allowed
from console import system
from console.admin import site
from core.access import session_required


@require_safe
@session_required
def root(request: HttpRequest) -> HttpResponse:
    if is_allowed(request.user, Permission.SYSTEM_READ):
        return redirect("console")
    return render(request, "console/welcome.html")


@require_safe
@permission_required(Permission.SYSTEM_READ)
def home(request: HttpRequest) -> HttpResponse:
    return render(request, "console/home.html", {"notices": system.notices()})


@require_safe
@permission_required(Permission.SYSTEM_READ)
def system_page(request: HttpRequest) -> HttpResponse:
    context = {"facts": system.facts(), "django_admin": site.has_permission(request)}
    return render(request, "console/system.html", context)
