from django.contrib.auth.decorators import login_required
from django.http import HttpRequest, HttpResponse
from django.shortcuts import redirect, render
from django.views.decorators.http import require_safe

from authorization.services import is_platform_owner
from console import system
from console.access import owner_required


@require_safe
@login_required
def root(request: HttpRequest) -> HttpResponse:
    if is_platform_owner(request.user):
        return redirect("console")
    return render(request, "console/welcome.html")


@require_safe
@owner_required
def home(request: HttpRequest) -> HttpResponse:
    return render(request, "console/home.html", {"notices": system.notices()})


@require_safe
@owner_required
def system_page(request: HttpRequest) -> HttpResponse:
    return render(request, "console/system.html", {"facts": system.facts()})
