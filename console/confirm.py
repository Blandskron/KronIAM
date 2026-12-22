"""Lo irreversible se confirma en el servidor: sin la confirmación, no ocurre nada."""

from django.http import HttpRequest, HttpResponse
from django.shortcuts import render


def ask(
    request: HttpRequest, title: str, text: str, label: str, cancel: str
) -> HttpResponse | None:
    """Página que dice qué pasará, o ``None`` si ya se confirmó y puede continuar.

    Sustituye a la pedida en su misma dirección, después de comprobar permiso y objeto.
    """
    if request.POST.get("confirmed") == "1":
        return None
    context = {"title": title, "text": text, "label": label, "cancel": cancel}
    return render(request, "console/confirm.html", context)
