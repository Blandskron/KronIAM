"""El nombre que ve quien entra desde una aplicación propia (ADR-25).

Solo en las páginas de acceso y solo si quien opera la plataforma la marcó como propia: las
demás aplicaciones no pueden presentarse como quien pide la contraseña.
"""

from typing import Any
from urllib.parse import parse_qs, urlsplit

from django.http import HttpRequest
from django.urls import reverse

from accounts.services import PENDING
from applications.models import Client
from core import entry
from core.http import local_path

AUTHORIZE = "oidc-authorize"
PAGES = frozenset(
    {AUTHORIZE, "login", "second-factor", "passkey-login", "login-code", "login-code-enter"}
    | {"external-login", "external-callback", "recover", "set-password", "signup", "signup-finish"}
)


def context(request: HttpRequest) -> dict[str, Any]:
    match = request.resolver_match
    if match is None or match.url_name not in PAGES:
        return {}
    return {"application_name": _name(_request_of(request, match.url_name))}


def _request_of(request: HttpRequest, page: str) -> str:
    """La petición de la aplicación por la que se está en esta página, o vacío."""
    if page == AUTHORIZE:
        return request.get_full_path()
    if given := request.POST.get("next") or request.GET.get("next"):
        return given
    if page == "second-factor" and (pending := request.session.get(PENDING)):
        return str(pending.get("target", ""))
    return entry.recall(request)


def _name(path: str) -> str:
    # Uno de otro sitio no se seguirá: tampoco presta su nombre.
    path = local_path(path, "")
    try:
        parts = urlsplit(path)
        found = parse_qs(parts.query).get("client_id", [])
    except ValueError:
        return ""
    if parts.path != reverse(AUTHORIZE) or len(found) != 1 or "\0" in found[0]:
        return ""
    client = Client.objects.filter(client_id=found[0]).first()
    if client is None or not client.application.first_party or not client.is_usable(None):
        return ""
    return client.application.name
