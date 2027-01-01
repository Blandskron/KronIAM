"""El esquema OpenAPI y las dos páginas que lo enseñan, sin nada de fuera."""

import secrets

from django.http import HttpRequest, HttpResponse, JsonResponse
from django.shortcuts import render
from django.views.decorators.http import require_safe

from api.schema import openapi
from core.access import public
from core.middleware import SecurityHeadersMiddleware

# Dos hojas fijas que ReDoc inserta sin ese valor, la primera vacía. Son de la versión instalada.
REDOC_STYLES = (
    "'sha256-47DEQpj8HBSa+/TImW+5JCeuQeRkm5NMpJWZG3hSuFU=' "
    "'sha256-QMIg+bpjm3JdElJ388KYke01izlUW0UoNOeKjpMxdgc='"
)


@public
@require_safe
def schema(request: HttpRequest) -> HttpResponse:
    """El mismo en cada instalación y publicado en el repositorio: no dice nada de esta."""
    return JsonResponse(openapi(), json_dumps_params={"ensure_ascii": False})


@public
@require_safe
def swagger(request: HttpRequest) -> HttpResponse:
    return render(request, "api/swagger.html")


@public
@require_safe
def redoc(request: HttpRequest) -> HttpResponse:
    # ReDoc inserta sus estilos: un valor de un solo uso evita abrir la política a cualquiera.
    nonce = secrets.token_urlsafe(16)
    response = render(request, "api/redoc.html", {"nonce": nonce})
    response["Content-Security-Policy"] = SecurityHeadersMiddleware.POLICY.replace(
        "style-src 'self'", f"style-src 'self' 'nonce-{nonce}' {REDOC_STYLES}"
    )
    return response
