# Copyright (c) 2025 Blandskron SpA
# SPDX-License-Identifier: MIT

"""
Rutas para la documentación de la API con drf-spectacular.

Provee tres vistas:
    - /schema/   : especificación OpenAPI en formato JSON.
    - /swagger/  : interfaz Swagger UI.
    - /redoc/    : interfaz ReDoc.

Estas rutas permiten a desarrolladores y clientes consumir, probar
y documentar de forma interactiva los endpoints del proyecto.
"""

from django.urls import path
from drf_spectacular.views import (
    SpectacularAPIView,
    SpectacularSwaggerView,
    SpectacularRedocView,
)

urlpatterns = [
    path("schema/", SpectacularAPIView.as_view(), name="schema"),
    path(
        "swagger/", SpectacularSwaggerView.as_view(url_name="schema"), name="swagger-ui"
    ),
    path("redoc/", SpectacularRedocView.as_view(url_name="schema"), name="redoc"),
]
