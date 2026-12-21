# Copyright (c) 2025 Blandskron SpA
# SPDX-License-Identifier: MIT

"""
Paquete de Vistas (Views) del servicio de autenticación.

Este archivo centraliza las importaciones de las vistas principales
para facilitar su uso en rutas, tests u otros componentes del proyecto.

Incluye:
    - RegisterView: manejo del registro de nuevos usuarios.
    - LoginView: autenticación de usuarios y generación de tokens.
    - LogoutView: cierre de sesión e invalidación de tokens.
    - MeView: recuperación de información del usuario autenticado.
"""

from .register_view import RegisterView
from .login_view import LoginView
from .logout_view import LogoutView
from .me_view import MeView
from .refresh_view import RefreshView

__all__ = ["RegisterView", "LoginView", "LogoutView", "MeView", "RefreshView"]
