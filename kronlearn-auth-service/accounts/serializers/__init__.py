# Copyright (c) 2025 Blandskron SpA
# SPDX-License-Identifier: MIT

"""
Paquete de Serializers del servicio de autenticación.

Este archivo actúa como punto de entrada unificado para importar los serializers
más relevantes del módulo, facilitando su uso en vistas, tests y otros componentes.

Incluye:
    - RegisterSerializer: Maneja validación y creación de usuarios.
    - LoginSerializer: Maneja autenticación de credenciales y generación de tokens.
    - UserSerializer: Expone información pública y de perfil del usuario.
"""

from .register_serializer import RegisterSerializer
from .login_serializer import LoginSerializer
from .user_serializer import UserSerializer

__all__ = ["RegisterSerializer", "LoginSerializer", "UserSerializer"]
