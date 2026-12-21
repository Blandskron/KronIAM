# Copyright (c) 2025 Blandskron SpA
# SPDX-License-Identifier: MIT

"""
Configuración global de URLs para el proyecto `authproject`.

Rutas principales:
    - /admin/ : panel de administración de Django.
    - /auth/  : endpoints del microservicio de autenticación (accounts.urls).
    - /docs/  : documentación de la API (generada con drf-spectacular).

Notas:
    - Se sirven archivos estáticos según la configuración en `settings.py`.
    - Este archivo es el punto de entrada para el enrutamiento global.
"""

from django.contrib import admin
from django.db import connection
from django.http import JsonResponse
from django.urls import path, include
from django.conf import settings
from django.conf.urls.static import static
from django.views.decorators.http import require_GET


@require_GET
def health_view(_request):
    return JsonResponse({"status": "ok", "service": "kronlearn-auth-service"})


@require_GET
def ready_view(_request):
    checks = {"database": "ok", "jwt_keys": "ok"}
    ready = True

    try:
        with connection.cursor() as cursor:
            cursor.execute("SELECT 1")
    except Exception:
        checks["database"] = "error"
        ready = False

    jwt_cfg = getattr(settings, "SIMPLE_JWT", {})
    if not jwt_cfg.get("SIGNING_KEY") or not jwt_cfg.get("VERIFYING_KEY"):
        checks["jwt_keys"] = "missing"
        ready = False

    status_code = 200 if ready else 503
    return JsonResponse(
        {
            "status": "ready" if ready else "degraded",
            "service": "kronlearn-auth-service",
            "checks": checks,
        },
        status=status_code,
    )


urlpatterns = [
    path("health", health_view),
    path("ready", ready_view),
    path("admin/", admin.site.urls),
    path("auth/", include("accounts.urls")),
]

if getattr(settings, "ENABLE_API_DOCS", settings.DEBUG):
    urlpatterns.append(path("docs/", include("docs.urls")))

# Configuración para servir archivos estáticos en desarrollo
urlpatterns += static(settings.STATIC_URL, document_root=settings.STATIC_ROOT)
