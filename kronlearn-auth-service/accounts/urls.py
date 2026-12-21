# Copyright (c) 2025 Blandskron SpA
# SPDX-License-Identifier: MIT

"""
Rutas principales del servicio de autenticación.

Endpoints expuestos:
    - POST /register/ : crea un nuevo usuario y lo asigna a un grupo (admin/user).
    - POST /login/    : autentica un usuario y devuelve tokens JWT.
    - POST /logout/   : invalida el token de refresh (blacklist).
    - GET  /me/       : devuelve los datos del usuario autenticado actual.

Cada endpoint está documentado en los viewsets con `drf-spectacular` para
generar la especificación OpenAPI/Swagger.
"""

from django.urls import path
from .views import RegisterView, LoginView, LogoutView, MeView, RefreshView
from .views.me_view import MeExportView
from .views.password_view import (
    ChangePasswordView,
    PasswordResetConfirmView,
    PasswordResetRequestView,
)

urlpatterns = [
    path("register/", RegisterView.as_view(), name="register"),
    path("login/", LoginView.as_view(), name="login"),
    path("logout/", LogoutView.as_view(), name="logout"),
    path("me/", MeView.as_view(), name="me"),
    path("me/export/", MeExportView.as_view(), name="me_export"),
    path("refresh/", RefreshView.as_view(), name="token_refresh"),
    path("password/change/", ChangePasswordView.as_view(), name="password_change"),
    path("password/reset/", PasswordResetRequestView.as_view(), name="password_reset"),
    path("password/reset/confirm/", PasswordResetConfirmView.as_view(), name="password_reset_confirm"),
]
